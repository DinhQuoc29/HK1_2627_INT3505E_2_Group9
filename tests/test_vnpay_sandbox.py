"""VNPay sandbox settles only signed callbacks and refunds reserved stock once."""

from datetime import timedelta

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.main import app
from backend.commerce.catalog.models import Inventory
from backend.commerce.orders.models import Payment, PaymentAllocation, ShopOrder, VnpayPaymentIntent, VnpayRefund
from backend.commerce.payments import vnpay
from backend.commerce.payments.service import expire_due

from marketplace_helpers import checkout_db, login_all, market, pay, register, reviewed_cart  # noqa: F401
from test_buyer_checkout import callback


def start(client, market, buyer):
    body = reviewed_cart(client, buyer, market.products)
    result = pay(client, buyer, body)
    assert result.status_code == 201, result.text
    return body, result.json()


def test_signed_ipn_creates_one_multi_shop_payment_and_refunds_one_shop(market, monkeypatch):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        body, receipt = start(client, market, buyer)
        order_ids = [int(row["shop_order_id"]) for row in receipt["orders"]]
        assert receipt["intent_status"] == "pending"
        assert all(row["status"] == "awaiting_payment" for row in receipt["orders"])
        assert pay(client, buyer, body).status_code == 200
        with market.sessions() as session:
            assert session.scalar(select(func.count()).select_from(Payment)) == 0
            assert session.get(Inventory, int(market.products[0])).quantity == 1
        base = f"/api/v1/shops/{market.shops[0]}/orders/{order_ids[0]}"
        assert client.post(f"{base}/dispatch", headers=market.headers["seller"]).status_code == 409

        valid = callback(receipt)
        ipn = "/api/v1/payments/vnpay/ipn"
        assert client.get(ipn, params=valid | {"vnp_SecureHash": "0" * 128}).json()["RspCode"] == "97"
        assert client.get(ipn, params=callback(receipt, amount=100)).json()["RspCode"] == "04"
        assert client.get("/api/v1/payments/vnpay/return", params=valid | {"vnp_SecureHash": "0" * 128},
                          follow_redirects=False).status_code == 400
        assert client.get(f"/api/v1/checkouts/{receipt['checkout_id']}", headers=buyer).json()["intent_status"] == "pending"
        assert client.get("/api/v1/payments/vnpay/return", params=valid,
                          follow_redirects=False).status_code == 303
        assert client.get(ipn, params=valid).json()["RspCode"] == "02"
        assert client.get(ipn, params=valid).json()["RspCode"] == "02"
        paid = client.get(f"/api/v1/checkouts/{receipt['checkout_id']}", headers=buyer).json()
        assert paid["intent_status"] == "paid"
        assert all(row["status"] == "paid" for row in paid["orders"])
        with market.sessions() as session:
            payment = session.get(Payment, int(receipt["checkout_id"]))
            assert payment.amount == int(receipt["amount_vnd"])
            assert session.scalar(select(func.sum(PaymentAllocation.amount))) == payment.amount

        cancelled = client.post(f"/api/v1/orders/{order_ids[0]}/cancel", headers=buyer)
        assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
        with market.sessions() as session:
            refund = session.scalar(select(VnpayRefund))
            assert refund.amount_vnd == int(receipt["orders"][0]["amount_vnd"])
            refund_id = refund.id
            assert session.get(PaymentAllocation, order_ids[0]).reversed_at is None

        def fake_post(url, *, json, timeout):
            assert url == vnpay.TRANSACTION_URL and timeout == 10
            assert json["vnp_TransactionType"] == "03"
            values = {
                "vnp_ResponseId": "response123", "vnp_Command": "refund", "vnp_ResponseCode": "00",
                "vnp_Message": "Success", "vnp_TmnCode": "TEST1234", "vnp_TxnRef": json["vnp_TxnRef"],
                "vnp_Amount": json["vnp_Amount"], "vnp_BankCode": "NCB",
                "vnp_PayDate": "20261214121000", "vnp_TransactionNo": "765432",
                "vnp_TransactionType": "03", "vnp_TransactionStatus": "00",
                "vnp_OrderInfo": json["vnp_OrderInfo"],
            }
            values["vnp_SecureHash"] = vnpay.sign("sandbox-secret-for-tests", "|".join(
                values[key] for key in vnpay.REFUND_RESPONSE_FIELDS))
            return httpx.Response(200, json=values, request=httpx.Request("POST", url))

        monkeypatch.setattr(httpx, "post", fake_post)
        sent = client.post(f"/api/v1/admin/vnpay-refunds/{refund_id}/send", headers=market.headers["admin"])
        assert sent.status_code == 200, sent.text
        assert sent.json()["status"] == "confirmed"
        assert client.post(f"/api/v1/admin/vnpay-refunds/{refund_id}/send",
                           headers=market.headers["admin"]).status_code == 409
        with market.sessions() as session:
            assert session.get(PaymentAllocation, order_ids[0]).reversed_at is not None
            assert session.get(ShopOrder, order_ids[1]).status == "paid"


def test_expiry_and_late_success_release_stock_and_queue_refund(market, monkeypatch):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        _, receipt = start(client, market, buyer)
        with market.sessions.begin() as session:
            intent = session.get(VnpayPaymentIntent, int(receipt["checkout_id"]))
            intent.created_at -= timedelta(hours=1)
            intent.expires_at -= timedelta(hours=1)
        with market.sessions() as session:
            assert expire_due(session) == 1
            assert expire_due(session) == 0
        expired = client.get(f"/api/v1/checkouts/{receipt['checkout_id']}", headers=buyer).json()
        assert expired["intent_status"] == "expired"
        assert all(row["status"] == "cancelled" for row in expired["orders"])
        with market.sessions() as session:
            assert session.get(Inventory, int(market.products[0])).quantity == 2
        assert client.get("/api/v1/payments/vnpay/ipn", params=callback(receipt)).json()["RspCode"] == "00"
        with market.sessions() as session:
            assert session.get(VnpayPaymentIntent, int(receipt["checkout_id"])).status == "late_paid"
            assert session.scalar(select(func.count()).select_from(Payment)) == 0
            assert session.scalar(select(func.count()).select_from(VnpayRefund)) == 1
            assert session.get(Inventory, int(market.products[0])).quantity == 2


def test_admin_query_reconciles_signed_success_and_rejects_bad_signature(market, monkeypatch):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        _, receipt = start(client, market, buyer)
        checkout_id = receipt["checkout_id"]
        url = f"/api/v1/admin/vnpay-intents/{checkout_id}/reconcile"
        assert client.post(url, headers=buyer).status_code == 403

        valid_signature = False
        corrupt_response = True

        def fake_post(url, *, json, timeout):
            nonlocal valid_signature
            assert url == vnpay.TRANSACTION_URL and timeout == 10
            assert json["vnp_Command"] == "querydr"
            valid_signature = json["vnp_SecureHash"] == vnpay.sign(
                "sandbox-secret-for-tests", "|".join(json[key] for key in vnpay.QUERY_FIELDS))
            values = {
                "vnp_ResponseId": "response123", "vnp_Command": "querydr", "vnp_ResponseCode": "00",
                "vnp_Message": "Success", "vnp_TmnCode": "TEST1234", "vnp_TxnRef": json["vnp_TxnRef"],
                "vnp_Amount": receipt["amount_vnd"] + "00", "vnp_BankCode": "NCB",
                "vnp_PayDate": "20261214120000", "vnp_TransactionNo": "987654",
                "vnp_TransactionType": "", "vnp_TransactionStatus": "00", "vnp_OrderInfo": "",
                "vnp_PromotionCode": "", "vnp_PromotionAmount": "",
            }
            values["vnp_SecureHash"] = vnpay.sign("sandbox-secret-for-tests", "|".join(
                values[key] for key in vnpay.QUERY_RESPONSE_FIELDS))
            if corrupt_response:
                values["vnp_SecureHash"] = "0" * 128
            return httpx.Response(200, json=values, request=httpx.Request("POST", url))

        monkeypatch.setattr(httpx, "post", fake_post)
        assert client.post(url, headers=market.headers["admin"]).status_code == 502
        corrupt_response = False
        result = client.post(url, headers=market.headers["admin"])
        assert valid_signature and result.status_code == 200, result.text
        assert result.json() == {"status": "reconciled", "response_code": "00"}
        assert client.get(f"/api/v1/checkouts/{checkout_id}", headers=buyer).json()["intent_status"] == "paid"


def test_failed_ipn_and_duplicate_return_params_do_not_mark_paid(market, monkeypatch):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        _, receipt = start(client, market, buyer)
        failed = callback(receipt, response_code="24", transaction_status="02")
        assert client.get("/api/v1/payments/vnpay/ipn", params=failed).json()["RspCode"] == "00"
        assert client.get("/api/v1/payments/vnpay/return?x=1&x=2", follow_redirects=False).status_code == 400
        with market.sessions() as session:
            assert session.get(VnpayPaymentIntent, int(receipt["checkout_id"])).status == "failed"
            assert session.scalar(select(func.count()).select_from(Payment)) == 0
            assert session.get(Inventory, int(market.products[0])).quantity == 2
