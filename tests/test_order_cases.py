"""COD delivery disputes and returns preserve stock and money evidence."""

from datetime import timedelta

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.main import app
from backend.commerce.audit import AuditEvent
from backend.commerce.catalog.models import Inventory
from backend.commerce.orders.models import CodOrderPayment, ShopOrder

from marketplace_helpers import checkout_db, login_all, market, pay, paid_checkout, register, reviewed_cart  # noqa: F401
from backend.commerce.orders.models import VnpayRefund
from backend.commerce.payments import vnpay
from test_cod_checkout import cod_confirmation


def place_cod(client, market, buyer):
    reviewed_cart(client, buyer, market.products)
    cart = client.get("/api/v1/cart", headers=buyer).json()
    response = pay(client, buyer, cod_confirmation(cart))
    assert response.status_code == 201, response.text
    return response.json()


def dispatch(client, market, order_id, index):
    base = f"/api/v1/shops/{market.shops[index]}/orders/{order_id}"
    seller = market.headers["seller" if index == 0 else "other_seller"]
    assert client.post(f"{base}/confirm", headers=seller).status_code == 200
    assert client.post(f"{base}/dispatch", headers=seller).status_code == 200
    return base, seller


def test_vnpay_buyer_confirms_delivery_and_requests_return(market, monkeypatch):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        receipt = paid_checkout(client, buyer, reviewed_cart(client, buyer, market.products[:1]))
        order = receipt["orders"][0]
        order_id = order["shop_order_id"]
        product_id = order["items"][0]["product_id"]
        seller = market.headers["seller"]
        base = f"/api/v1/shops/{market.shops[0]}/orders/{order_id}"
        buyer_path = f"/api/v1/orders/{order_id}"

        assert client.post(f"{buyer_path}/confirm-receipt", headers=buyer).status_code == 409
        assert client.post(f"{base}/dispatch", headers=seller).status_code == 200
        assert client.post(f"{base}/deliver", headers=seller).json()["code"] == "buyer_confirmation_required"
        assert client.post("/api/v1/reviews", headers=buyer, json={
            "order_id": order_id, "product_id": product_id, "rating": 5,
        }).status_code == 409
        delivered = client.post(f"{buyer_path}/confirm-receipt", headers=buyer)
        assert delivered.status_code == 200 and delivered.json()["status"] == "delivered"
        assert client.post(f"{buyer_path}/confirm-receipt", headers=buyer).json() == delivered.json()
        checkout_receipt = client.get(f"/api/v1/checkouts/{receipt['checkout_id']}", headers=buyer)
        assert checkout_receipt.status_code == 200
        assert checkout_receipt.json()["orders"][0]["status"] == "delivered"
        assert client.post("/api/v1/reviews", headers=buyer, json={
            "order_id": order_id, "product_id": product_id, "rating": 5,
        }).status_code == 201

        requested = client.post(f"{buyer_path}/cases", headers=buyer, json={
            "kind": "return_request", "reason": "wrong_item", "details": "Different product delivered",
        })
        assert requested.status_code == 201 and requested.json()["payment_method"] == "vnpay"
        case_id = requested.json()["id"]
        case_path = f"/api/v1/shops/{market.shops[0]}/order-cases/{case_id}"
        assert client.post(f"{case_path}/decide", headers=seller, json={
            "decision": "approve", "reason": "Different product verified",
        }).status_code == 200
        returned = client.post(f"{case_path}/mark-returned", headers=seller)
        assert returned.status_code == 200 and returned.json()["status"] == "refund_pending"
        assert returned.json()["refund_amount_vnd"] == order["amount_vnd"]
        assert client.post(f"{case_path}/mark-returned", headers=seller).json() == returned.json()
        assert client.post(f"{case_path}/record-refund", headers=seller,
                           json={"refund_reference": "manual"}).status_code == 409
        with market.sessions() as session:
            refunds = session.scalars(select(VnpayRefund)).all()
            assert len(refunds) == 1 and refunds[0].amount_vnd == int(order["amount_vnd"])
            refund_id = refunds[0].id

        def successful_refund(url, *, json, timeout):
            assert url == vnpay.TRANSACTION_URL and timeout == 10
            data = {
                "vnp_ResponseId": "return-case-1", "vnp_Command": "refund",
                "vnp_ResponseCode": "00", "vnp_Message": "Success",
                "vnp_TmnCode": "TEST1234", "vnp_TxnRef": json["vnp_TxnRef"],
                "vnp_Amount": json["vnp_Amount"], "vnp_BankCode": "NCB",
                "vnp_PayDate": "20261214121000", "vnp_TransactionNo": "987654",
                "vnp_TransactionType": json["vnp_TransactionType"],
                "vnp_TransactionStatus": "00", "vnp_OrderInfo": json["vnp_OrderInfo"],
            }
            data["vnp_SecureHash"] = vnpay.sign(
                "sandbox-secret-for-tests", "|".join(data[key] for key in vnpay.REFUND_RESPONSE_FIELDS)
            )
            return httpx.Response(200, json=data, request=httpx.Request("POST", url))

        monkeypatch.setattr(httpx, "post", successful_refund)
        sent = client.post(f"/api/v1/admin/vnpay-refunds/{refund_id}/send",
                           headers=market.headers["admin"])
        assert sent.status_code == 200 and sent.json()["status"] == "confirmed"
        refunded = client.get(f"{buyer_path}/cases", headers=buyer).json()["items"][0]
        assert refunded["status"] == "refunded" and refunded["refund_reference"] == "VNPAY-return-case-1"


def test_vnpay_delivery_issue_can_be_resolved_by_admin(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        receipt = paid_checkout(client, buyer, reviewed_cart(client, buyer, market.products))
        first, second = [item["shop_order_id"] for item in receipt["orders"]]
        for order_id, shop_id, seller_key in (
            (first, market.shops[0], "seller"),
            (second, market.shops[1], "other_seller"),
        ):
            base = f"/api/v1/shops/{shop_id}/orders/{order_id}"
            assert client.post(f"{base}/dispatch", headers=market.headers[seller_key]).status_code == 200
            issue = client.post(f"/api/v1/orders/{order_id}/cases", headers=buyer, json={
                "kind": "delivery_issue", "reason": "not_received", "details": "Parcel not received",
            })
            assert issue.status_code == 201
            assert client.post(f"/api/v1/orders/{order_id}/confirm-receipt", headers=buyer).status_code == 409
            decision = "confirm_delivered" if order_id == first else "cancel_delivery"
            resolved = client.post(f"/api/v1/admin/order-cases/{issue.json()['id']}/resolve",
                                   headers=market.headers["admin"],
                                   json={"decision": decision, "reason": "Carrier evidence reviewed"})
            assert resolved.status_code == 200
        assert client.get(f"/api/v1/orders/{first}", headers=buyer).json()["status"] == "delivered"
        assert client.get(f"/api/v1/orders/{second}", headers=buyer).json()["status"] == "cancelled"
        with market.sessions() as session:
            refunds = session.scalars(select(VnpayRefund)).all()
            assert len(refunds) == 1 and refunds[0].shop_order_id == int(second)


def test_delivery_issue_admin_decision_and_manual_refund(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        _, stranger = register(client)
        receipt = place_cod(client, market, buyer)
        first, second = [row["shop_order_id"] for row in receipt["orders"]]
        first_base, first_seller = dispatch(client, market, first, 0)
        second_base, second_seller = dispatch(client, market, second, 1)
        assert client.post(f"{first_base}/record-collection", headers=first_seller).status_code == 200

        body = {"kind": "delivery_issue", "reason": "not_received", "details": "Tracking says delivered"}
        issue = client.post(f"/api/v1/orders/{first}/cases", headers=buyer, json=body)
        assert issue.status_code == 201, issue.text
        case = issue.json()
        assert client.post(f"/api/v1/orders/{first}/cases", headers=buyer, json=body).status_code == 200
        assert client.post(f"/api/v1/orders/{first}/confirm-receipt", headers=buyer).status_code == 409
        assert client.get(f"/api/v1/orders/{first}/cases", headers=stranger).status_code == 404
        assert client.get(f"/api/v1/shops/{market.shops[1]}/orders/{first}/cases",
                          headers=second_seller).status_code == 404
        seller_decision = client.post(f"/api/v1/shops/{market.shops[0]}/order-cases/{case['id']}/decide",
                                      headers=first_seller,
                                      json={"decision": "cancel_delivery", "reason": "No parcel arrived"})
        assert seller_decision.status_code == 409

        admin = market.headers["admin"]
        admin_cases = client.get("/api/v1/admin/order-cases", headers=admin).json()["items"]
        assert [row["id"] for row in admin_cases] == [case["id"]]
        admin_path = f"/api/v1/admin/order-cases/{case['id']}"
        resolved = client.post(f"{admin_path}/resolve", headers=admin,
                               json={"decision": "cancel_delivery", "reason": "Carrier confirms parcel lost"})
        assert resolved.status_code == 200, resolved.text
        assert resolved.json()["status"] == "refund_pending"
        assert resolved.json()["refund_amount_vnd"] == receipt["orders"][0]["amount_due_vnd"]
        assert client.post(f"{admin_path}/resolve", headers=admin,
                           json={"decision": "cancel_delivery", "reason": "Carrier confirms parcel lost"}).json() == resolved.json()
        assert client.get(f"/api/v1/orders/{first}", headers=buyer).json()["status"] == "cancelled"
        with market.sessions() as session:
            assert session.get(Inventory, int(market.products[0])).quantity == 1
            assert session.get(CodOrderPayment, int(first)).collection_status == "collected"
        assert client.post(f"{admin_path}/record-refund", headers=admin,
                           json={"refund_reference": " "}).status_code == 422
        refunded = client.post(f"{admin_path}/record-refund", headers=admin,
                               json={"refund_reference": "BANK-REF-001"})
        assert refunded.status_code == 200 and refunded.json()["status"] == "refunded"
        assert client.post(f"{admin_path}/record-refund", headers=admin,
                           json={"refund_reference": "BANK-REF-001"}).json() == refunded.json()
        assert client.post(f"{admin_path}/record-refund", headers=admin,
                           json={"refund_reference": "OTHER"}).status_code == 409
        assert client.post(f"{admin_path}/mark-returned", headers=admin).status_code == 200
        assert client.post(f"{admin_path}/mark-returned", headers=admin).status_code == 200
        with market.sessions() as session:
            assert session.get(Inventory, int(market.products[0])).quantity == 2

        second_issue = client.post(f"/api/v1/orders/{second}/cases", headers=buyer, json=body).json()
        second_path = f"/api/v1/admin/order-cases/{second_issue['id']}"
        cancelled = client.post(f"{second_path}/resolve", headers=admin,
                                json={"decision": "cancel_delivery", "reason": "Parcel returned undelivered"})
        assert cancelled.status_code == 200 and cancelled.json()["status"] == "resolved_cancelled"
        assert cancelled.json()["refund_amount_vnd"] is None
        with market.sessions() as session:
            assert session.get(CodOrderPayment, int(second)).collection_status == "voided"


def test_return_window_seller_decision_stock_and_refund(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        receipt = place_cod(client, market, buyer)
        order_id = receipt["orders"][0]["shop_order_id"]
        base, seller = dispatch(client, market, order_id, 0)
        assert client.post(f"{base}/record-collection", headers=seller).status_code == 200
        assert client.post(f"/api/v1/orders/{order_id}/confirm-receipt", headers=buyer).status_code == 200
        body = {"kind": "return_request", "reason": "wrong_item", "details": "Received a different product"}
        requested = client.post(f"/api/v1/orders/{order_id}/cases", headers=buyer, json=body)
        assert requested.status_code == 201, requested.text
        case = requested.json()
        assert case["status"] == "open"
        seller_path = f"/api/v1/shops/{market.shops[0]}/order-cases/{case['id']}"
        assert client.post(f"{seller_path}/mark-returned", headers=seller).status_code == 409
        assert client.post(f"{seller_path}/decide", headers=market.headers["other_seller"],
                           json={"decision": "approve", "reason": "Wrong product confirmed"}).status_code == 403
        approved = client.post(f"{seller_path}/decide", headers=seller,
                               json={"decision": "approve", "reason": "Wrong product confirmed"})
        assert approved.status_code == 200 and approved.json()["status"] == "approved"
        returned = client.post(f"{seller_path}/mark-returned", headers=seller)
        assert returned.status_code == 200 and returned.json()["status"] == "refund_pending"
        assert returned.json()["refund_amount_vnd"] == receipt["orders"][0]["amount_due_vnd"]
        assert client.post(f"{seller_path}/mark-returned", headers=seller).json() == returned.json()
        with market.sessions() as session:
            assert session.get(Inventory, int(market.products[0])).quantity == 2
        refunded = client.post(f"{seller_path}/record-refund", headers=seller,
                               json={"refund_reference": "CASH-RETURN-001"})
        assert refunded.status_code == 200 and refunded.json()["status"] == "refunded"
        assert refunded.json()["refund_reference"] == "CASH-RETURN-001"
        with market.sessions() as session:
            actions = session.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all()
        assert actions.count("order.return_received") == 1
        assert actions.count("order.refund_recorded") == 1

        other_id = receipt["orders"][1]["shop_order_id"]
        other_base, other_seller = dispatch(client, market, other_id, 1)
        assert client.post(f"/api/v1/orders/{other_id}/confirm-receipt", headers=buyer).status_code == 409
        assert client.post(f"{other_base}/record-collection", headers=other_seller).status_code == 200
        assert client.post(f"/api/v1/orders/{other_id}/confirm-receipt", headers=buyer).status_code == 200
        with market.sessions.begin() as session:
            older = session.get(ShopOrder, int(other_id))
            older.dispatched_at -= timedelta(days=8)
            older.delivered_at -= timedelta(days=8)
        late = client.post(f"/api/v1/orders/{other_id}/cases", headers=buyer, json=body)
        assert late.status_code == 409 and late.json()["code"] == "return_window_closed"


def test_admin_can_override_rejected_return_without_restoring_stock_early(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        receipt = place_cod(client, market, buyer)
        order_id = receipt["orders"][0]["shop_order_id"]
        _, seller = dispatch(client, market, order_id, 0)
        # An admin can resolve a disputed delivery even when collection is still pending.
        issue = client.post(f"/api/v1/orders/{order_id}/cases", headers=buyer,
                            json={"kind": "delivery_issue", "reason": "not_received", "details": "Parcel missing"})
        assert issue.status_code == 201
        resolution = client.post(f"/api/v1/admin/order-cases/{issue.json()['id']}/resolve",
                                 headers=market.headers["admin"],
                                 json={"decision": "confirm_delivered", "reason": "Signed delivery verified"})
        assert resolution.status_code == 200 and resolution.json()["status"] == "resolved_delivered"
        created = client.post(f"/api/v1/orders/{order_id}/cases", headers=buyer,
                              json={"kind": "return_request", "reason": "damaged", "details": "Broken on arrival"})
        assert created.status_code == 201
        case_id = created.json()["id"]
        shop_case = f"/api/v1/shops/{market.shops[0]}/order-cases/{case_id}"
        rejected = client.post(f"{shop_case}/decide", headers=seller,
                               json={"decision": "reject", "reason": "Photo was unclear"})
        assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
        with market.sessions() as session:
            assert session.get(Inventory, int(market.products[0])).quantity == 1
        admin_case = f"/api/v1/admin/order-cases/{case_id}"
        approved = client.post(f"{admin_case}/resolve", headers=market.headers["admin"],
                               json={"decision": "approve", "reason": "Additional photo shows damage"})
        assert approved.status_code == 200 and approved.json()["status"] == "approved"
        assert client.post(f"{shop_case}/mark-returned", headers=seller).json()["status"] == "returned"
        with market.sessions() as session:
            assert session.get(Inventory, int(market.products[0])).quantity == 2
            assert session.get(CodOrderPayment, int(order_id)).collection_status == "voided"
