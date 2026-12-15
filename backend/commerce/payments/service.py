"""Transactional VNPay settlement, expiry, and refund accounting."""

from datetime import UTC
from uuid import uuid4

import httpx
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.commerce.cases.models import OrderCase
from backend.commerce.notifications.service import notify_buyer, notify_sellers
from backend.commerce.orders import queries as order_queries
from backend.commerce.orders.models import (
    Checkout, Payment, PaymentAllocation, ShopOrder, VnpayOrderAmount, VnpayPaymentIntent, VnpayRefund,
)
from backend.messaging.outbox import append_event

from . import vnpay


def _cancel_reserved(session: Session, intent: VnpayPaymentIntent, status: str, now) -> None:
    orders = session.scalars(select(ShopOrder).where(ShopOrder.checkout_id == intent.checkout_id)
                             .order_by(ShopOrder.id).with_for_update()).all()
    for order in orders:
        if order.status != "awaiting_payment":
            raise RuntimeError("A pending VNPay intent has a non-reserved shop order")
        if not order_queries.restore_order_stock(session, order_queries.order_items(session, order.id)):
            raise RuntimeError("Inventory capacity exceeded while releasing VNPay reservation")
        order.status, order.cancelled_at = "cancelled", now
    intent.status, intent.finalized_at = status, now


def expire_due(session: Session, *, limit: int = 100) -> int:
    now = session.scalar(select(func.clock_timestamp()))
    intents = session.scalars(select(VnpayPaymentIntent).where(
        VnpayPaymentIntent.status == "pending", VnpayPaymentIntent.expires_at <= now)
        .order_by(VnpayPaymentIntent.expires_at).limit(limit).with_for_update(skip_locked=True)).all()
    for intent in intents:
        _cancel_reserved(session, intent, "expired", now)
    session.commit()
    return len(intents)


def settle_ipn(session: Session, params: dict[str, str]) -> dict[str, str]:
    try:
        config = vnpay.settings()
    except HTTPException:
        return {"RspCode": "99", "Message": "Gateway not configured"}
    if not vnpay.verify_callback(config, params):
        return {"RspCode": "97", "Message": "Invalid checksum"}
    txn_ref = params.get("vnp_TxnRef", "")
    intent = session.scalar(select(VnpayPaymentIntent).where(VnpayPaymentIntent.txn_ref == txn_ref)
                            .with_for_update())
    if intent is None:
        return {"RspCode": "01", "Message": "Order not found"}
    amount = params.get("vnp_Amount", "")
    if (params.get("vnp_TmnCode") != config.tmn_code or
            not amount.isdecimal() or int(amount) != intent.amount_vnd * 100):
        return {"RspCode": "04", "Message": "Invalid amount or merchant"}
    response_code = params.get("vnp_ResponseCode", "")
    transaction_status = params.get("vnp_TransactionStatus", "")
    if len(response_code) != 2 or len(transaction_status) != 2:
        return {"RspCode": "99", "Message": "Missing transaction status"}
    success = response_code == "00" and transaction_status == "00"
    transaction_no = params.get("vnp_TransactionNo", "")
    if success and (not transaction_no.isdecimal() or not params.get("vnp_PayDate", "").isdecimal()):
        return {"RspCode": "99", "Message": "Missing payment evidence"}
    if intent.status == "paid":
        return {"RspCode": "02", "Message": "Order already confirmed"}
    if intent.status in {"failed", "expired", "late_paid"}:
        if success and intent.status != "late_paid":
            intent.status = "late_paid"
            intent.transaction_no = transaction_no
            intent.pay_date = params["vnp_PayDate"]
            intent.response_code = response_code
            session.add(VnpayRefund(checkout_id=intent.checkout_id, shop_order_id=None,
                                    request_id=uuid4().hex, amount_vnd=intent.amount_vnd))
            session.commit()
            return {"RspCode": "00", "Message": "Late payment recorded for refund"}
        return {"RspCode": "02", "Message": "Order already confirmed"}

    now = session.scalar(select(func.clock_timestamp()))
    if now >= intent.expires_at:
        _cancel_reserved(session, intent, "expired", now)
        if success:
            intent.status = "late_paid"
            intent.transaction_no = transaction_no
            intent.pay_date = params["vnp_PayDate"]
            session.add(VnpayRefund(checkout_id=intent.checkout_id, shop_order_id=None,
                                    request_id=uuid4().hex, amount_vnd=intent.amount_vnd))
        intent.response_code = response_code
        session.commit()
        return {"RspCode": "00", "Message": "Expired payment reconciled"}

    if not success:
        _cancel_reserved(session, intent, "failed", now)
        intent.response_code = response_code
        session.commit()
        return {"RspCode": "00", "Message": "Payment failure recorded"}

    orders = session.execute(select(ShopOrder, VnpayOrderAmount)
                             .join(VnpayOrderAmount, VnpayOrderAmount.shop_order_id == ShopOrder.id)
                             .where(ShopOrder.checkout_id == intent.checkout_id)
                             .order_by(ShopOrder.id).with_for_update(of=ShopOrder)).all()
    if sum(amount.amount_vnd for _, amount in orders) != intent.amount_vnd:
        raise RuntimeError("VNPay allocation total differs from intent amount")
    session.add(Payment(checkout_id=intent.checkout_id, amount=intent.amount_vnd, paid_at=now))
    session.flush()
    for order, amounts in orders:
        if order.status != "awaiting_payment":
            raise RuntimeError("A pending VNPay intent has a non-reserved shop order")
        order.status = "paid"
        session.add(PaymentAllocation(shop_order_id=order.id, checkout_id=intent.checkout_id,
                                      amount=amounts.amount_vnd))
        append_event(session, "order.paid", {"shop_order_id": order.id})
        notify_sellers(session, order, "order_placed")
    intent.status, intent.finalized_at = "paid", now
    intent.response_code = response_code
    intent.transaction_no = transaction_no
    intent.pay_date = params["vnp_PayDate"]
    session.commit()
    return {"RspCode": "00", "Message": "Confirm Success"}


def return_checkout_id(session: Session, params: dict[str, str]) -> int:
    config = vnpay.settings()
    if not vnpay.verify_callback(config, params) or params.get("vnp_TmnCode") != config.tmn_code:
        raise HTTPException(400, "Invalid VNPay return signature")
    intent = session.scalar(select(VnpayPaymentIntent).where(
        VnpayPaymentIntent.txn_ref == params.get("vnp_TxnRef", "")))
    if intent is None or params.get("vnp_Amount") != str(intent.amount_vnd * 100):
        raise HTTPException(404, "Payment intent not found")
    return intent.checkout_id


def pending_refunds(session: Session) -> list[VnpayRefund]:
    return session.scalars(select(VnpayRefund).where(VnpayRefund.status.in_(("pending", "needs_review", "failed")))
                           .order_by(VnpayRefund.id.desc())).all()


def reconcile_intent(session: Session, checkout_id: int, ip_address: str) -> dict[str, str]:
    config = vnpay.settings()
    intent = session.get(VnpayPaymentIntent, checkout_id)
    if intent is None:
        raise HTTPException(404, "VNPay intent not found")
    now = session.scalar(select(func.clock_timestamp()))
    body = vnpay.query_request(config, uuid4().hex, intent.txn_ref,
                               intent.vnp_create_date, now, ip_address)
    try:
        response = httpx.post(vnpay.TRANSACTION_URL, json=body, timeout=10)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "VNPay transaction query is unavailable") from None
    if (not isinstance(data, dict) or not vnpay.verify_query_response(config, data) or
            data.get("vnp_Command") != "querydr" or
            data.get("vnp_TmnCode") != config.tmn_code or
            data.get("vnp_TxnRef") != intent.txn_ref):
        raise HTTPException(502, "VNPay query response failed verification")
    if data.get("vnp_ResponseCode") != "00":
        return {"status": "unresolved", "response_code": str(data.get("vnp_ResponseCode"))}
    if data.get("vnp_Amount") != str(intent.amount_vnd * 100):
        raise HTTPException(502, "VNPay query amount failed verification")
    transaction_status = str(data.get("vnp_TransactionStatus", ""))
    if transaction_status == "01":
        return {"status": "pending", "response_code": "00"}
    synthetic = {
        "vnp_Amount": str(intent.amount_vnd * 100), "vnp_TmnCode": config.tmn_code,
        "vnp_TxnRef": intent.txn_ref,
        "vnp_ResponseCode": "00" if transaction_status == "00" else "99",
        "vnp_TransactionStatus": transaction_status,
        "vnp_TransactionNo": str(data.get("vnp_TransactionNo", "")),
        "vnp_PayDate": str(data.get("vnp_PayDate", "")),
    }
    synthetic["vnp_SecureHash"] = vnpay.sign(config.secret, vnpay.canonical_query(synthetic))
    result = settle_ipn(session, synthetic)
    return {"status": "reconciled", "response_code": result["RspCode"]}


def send_refund(session: Session, refund_id: int, actor_id: int, ip_address: str) -> VnpayRefund:
    config = vnpay.settings()
    refund = session.scalar(select(VnpayRefund).where(VnpayRefund.id == refund_id).with_for_update())
    if refund is None:
        raise HTTPException(404, "Refund request not found")
    if refund.status != "pending":
        raise HTTPException(409, "This refund was already submitted or requires reconciliation")
    intent = session.get(VnpayPaymentIntent, refund.checkout_id)
    if intent.transaction_no is None:
        raise HTTPException(409, "No VNPay transaction is available for refund")
    intent_txn_ref = intent.txn_ref
    confirmed_total = session.scalar(select(func.coalesce(func.sum(VnpayRefund.amount_vnd), 0)).where(
        VnpayRefund.checkout_id == refund.checkout_id, VnpayRefund.status == "confirmed"))
    if confirmed_total + refund.amount_vnd > intent.amount_vnd:
        raise HTTPException(409, "Refunds would exceed the original payment")
    now = session.scalar(select(func.clock_timestamp()))
    request_body = vnpay.refund_request(
        config, refund.request_id, intent.txn_ref, refund.amount_vnd,
        intent.transaction_no, intent.vnp_create_date, full=refund.amount_vnd == intent.amount_vnd,
        actor=str(actor_id), created=now, ip_address=ip_address,
    )
    refund.status, refund.requested_by = "sending", actor_id
    session.commit()

    try:
        response = httpx.post(vnpay.TRANSACTION_URL, json=request_body, timeout=10)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError):
        data = None

    refund = session.scalar(select(VnpayRefund).where(VnpayRefund.id == refund_id).with_for_update())
    if refund.status != "sending":
        raise RuntimeError("Refund request changed during gateway call")
    finished = session.scalar(select(func.clock_timestamp()))
    refund.finalized_at = finished
    if (not isinstance(data, dict) or not vnpay.verify_refund_response(config, data) or
            data.get("vnp_Command") != "refund" or
            data.get("vnp_TmnCode") != config.tmn_code or
            data.get("vnp_TxnRef") != intent_txn_ref or
            data.get("vnp_Amount") != str(refund.amount_vnd * 100)):
        refund.status = "needs_review"
    else:
        refund.response_code = str(data.get("vnp_ResponseCode", ""))
        refund.response_id = str(data.get("vnp_ResponseId", ""))
        refund.transaction_no = str(data.get("vnp_TransactionNo", ""))
        if data.get("vnp_ResponseCode") == "00" and data.get("vnp_TransactionStatus") == "00":
            refund.status = "confirmed"
            if refund.shop_order_id is not None:
                allocation = session.get(PaymentAllocation, refund.shop_order_id)
                allocation.reversed_at = finished
                case = session.scalar(select(OrderCase).where(
                    OrderCase.shop_order_id == refund.shop_order_id,
                    OrderCase.status == "refund_pending",
                    OrderCase.refund_amount_vnd == refund.amount_vnd,
                ).with_for_update())
                if case is not None:
                    case.status, case.refunded_at = "refunded", finished
                    case.refund_actor_id = actor_id
                    case.refund_reference = f"VNPAY-{refund.response_id or refund.id}"
                    order = session.get(ShopOrder, refund.shop_order_id)
                    notify_buyer(session, order, "refund_recorded", case_id=case.id,
                                 key=f"case:{case.id}:refunded")
        else:
            refund.status = "failed"
    session.commit()
    return refund
