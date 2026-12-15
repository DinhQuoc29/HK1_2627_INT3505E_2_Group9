from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.errors import conflict
from backend.commerce.accounts.authentication import CurrentBuyer, CurrentUser
from backend.commerce.audit import record_audit
from backend.commerce.orders import queries as order_queries
from backend.commerce.orders.models import Checkout, CodOrderPayment, ShopOrder, VnpayOrderAmount, VnpayRefund
from backend.commerce.notifications.service import notify_admins, notify_buyer, notify_sellers
from backend.commerce.sellers.service import require_shop

from .models import OrderCase
from .schemas import AdminCasePage, CaseCreate, CaseDecision, OrderCaseList, OrderCaseOut, RefundRecord

RETURN_WINDOW = timedelta(days=7)


def _utc(value: datetime | None) -> datetime | None:
    return value.astimezone(UTC) if value is not None else None


def _view(session: Session, case: OrderCase, order: ShopOrder) -> OrderCaseOut:
    return OrderCaseOut(
        id=str(case.id), order_id=str(order.id), shop_id=str(order.shop_id),
        payment_method=session.get(Checkout, order.checkout_id).payment_method,
        kind=case.kind, reason=case.reason, details=case.details, status=case.status,
        created_at=case.created_at.astimezone(UTC), decided_at=_utc(case.decided_at),
        decision=case.decision, decision_reason=case.decision_reason,
        returned_at=_utc(case.returned_at), stock_restored_at=_utc(case.stock_restored_at),
        refund_amount_vnd=str(case.refund_amount_vnd) if case.refund_amount_vnd else None,
        refunded_at=_utc(case.refunded_at), refund_reference=case.refund_reference,
    )


def _owned_order(session: Session, buyer_id: int, order_id: int) -> ShopOrder:
    order = session.scalar(select(ShopOrder).join(Checkout, Checkout.id == ShopOrder.checkout_id)
                           .where(ShopOrder.id == order_id, Checkout.buyer_id == buyer_id))
    if order is None:
        raise HTTPException(404, "Order not found")
    return order


def create_case(session: Session, buyer: CurrentBuyer, order_id: int, body: CaseCreate) -> tuple[OrderCaseOut, bool]:
    order = order_queries.lock_buyer_order(session, buyer.user_id, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    checkout = session.get(Checkout, order.checkout_id)
    if checkout.payment_method not in {"cod", "vnpay"}:
        raise conflict("case_not_allowed", "Cases in this flow apply to COD and VNPay orders.")
    existing = session.scalar(select(OrderCase).where(OrderCase.shop_order_id == order.id,
                                                     OrderCase.kind == body.kind))
    if existing is not None:
        if (existing.reason, existing.details) == (body.reason, body.details):
            return _view(session, existing, order), False
        raise conflict("case_exists", "This order already has a case of this kind.")
    now = session.scalar(select(func.clock_timestamp()))
    if body.kind == "delivery_issue":
        if order.status != "shipping":
            raise conflict("case_not_allowed", "Report a delivery issue while the order is shipping.")
    elif order.status != "delivered" or order.delivered_at is None or now > order.delivered_at + RETURN_WINDOW:
        raise conflict("return_window_closed", "Returns must be requested within 7 days of confirmed receipt.")
    case = OrderCase(shop_order_id=order.id, buyer_id=buyer.user_id, kind=body.kind,
                     reason=body.reason, details=body.details)
    session.add(case)
    session.flush()
    record_audit(session, buyer.user_id, "order.case_opened", "order_case", case.id,
                 shop_order_id=order.id, kind=case.kind)
    notify_sellers(session, order, "case_opened", case_id=case.id, key=f"case:{case.id}:opened")
    if case.kind == "delivery_issue":
        notify_admins(session, order, "case_opened", case_id=case.id, key=f"case:{case.id}:opened")
    result = _view(session, case, order)
    session.commit()
    return result, True


def buyer_cases(session: Session, buyer: CurrentBuyer, order_id: int) -> OrderCaseList:
    order = _owned_order(session, buyer.user_id, order_id)
    cases = session.scalars(select(OrderCase).where(OrderCase.shop_order_id == order.id)
                            .order_by(OrderCase.id.desc())).all()
    return OrderCaseList(items=[_view(session, case, order) for case in cases])


def seller_cases(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> OrderCaseList:
    require_shop(session, seller, shop_id)
    order = session.scalar(select(ShopOrder).where(ShopOrder.id == order_id, ShopOrder.shop_id == shop_id))
    if order is None:
        raise HTTPException(404, "Order not found")
    cases = session.scalars(select(OrderCase).where(OrderCase.shop_order_id == order.id)
                            .order_by(OrderCase.id.desc())).all()
    return OrderCaseList(items=[_view(session, case, order) for case in cases])


def admin_cases(session: Session, status: str | None, limit: int, before_case_id: int | None) -> AdminCasePage:
    query = select(OrderCase, ShopOrder).join(ShopOrder, ShopOrder.id == OrderCase.shop_order_id)
    if status is not None:
        query = query.where(OrderCase.status == status)
    if before_case_id is not None:
        query = query.where(OrderCase.id < before_case_id)
    rows = session.execute(query.order_by(OrderCase.id.desc()).limit(limit + 1)).all()
    items = [_view(session, case, order) for case, order in rows[:limit]]
    return AdminCasePage(items=items, next_before_case_id=items[-1].id if len(rows) > limit else None)


def _lock_case(session: Session, actor: CurrentUser, case_id: int, shop_id: int | None) -> tuple[OrderCase, ShopOrder]:
    case_order_id = session.scalar(select(OrderCase.shop_order_id).where(OrderCase.id == case_id))
    if case_order_id is None:
        raise HTTPException(404, "Case not found")
    order = session.scalar(select(ShopOrder).where(ShopOrder.id == case_order_id).with_for_update()
                           .execution_options(populate_existing=True))
    if shop_id is not None:
        require_shop(session, actor, shop_id)
        if order.shop_id != shop_id:
            raise HTTPException(404, "Case not found")
    case = session.scalar(select(OrderCase).where(OrderCase.id == case_id).with_for_update()
                          .execution_options(populate_existing=True))
    return case, order


def decide_case(session: Session, actor: CurrentUser, case_id: int, body: CaseDecision,
                shop_id: int | None = None) -> OrderCaseOut:
    case, order = _lock_case(session, actor, case_id, shop_id)
    is_admin = actor.role == "admin" and shop_id is None
    if case.decision is not None:
        if (case.decision, case.decision_reason) == (body.decision, body.reason):
            session.rollback()
            return _view(session, case, order)
        if not (is_admin and case.kind == "return_request" and case.status == "rejected"
                and body.decision == "approve"):
            raise conflict("case_already_decided", "This case already has a decision.")
    now = session.scalar(select(func.clock_timestamp()))
    if case.kind == "delivery_issue":
        if not is_admin or body.decision not in {"confirm_delivered", "cancel_delivery"}:
            raise conflict("case_decision_not_allowed", "Admin resolves delivery issues.")
        if order.status != "shipping":
            raise conflict("case_decision_not_allowed", "The order is no longer shipping.")
        if body.decision == "confirm_delivered":
            order.status, order.delivered_at = "delivered", now
            case.status = "resolved_delivered"
        else:
            order.status, order.cancelled_at = "cancelled", now
            if session.get(Checkout, order.checkout_id).payment_method == "vnpay":
                amount = session.get(VnpayOrderAmount, order.id)
                if amount is None:
                    raise RuntimeError("VNPay order is missing its payment amount")
                case.status, case.refund_amount_vnd = "refund_pending", amount.amount_vnd
                session.add(VnpayRefund(checkout_id=order.checkout_id, shop_order_id=order.id,
                                        request_id=uuid4().hex, amount_vnd=amount.amount_vnd))
            else:
                due = session.scalar(select(CodOrderPayment).where(CodOrderPayment.shop_order_id == order.id)
                                     .with_for_update())
                if due.collection_status == "pending_collection":
                    due.collection_status = "voided"
                    case.status = "resolved_cancelled"
                else:
                    case.status = "refund_pending"
                    case.refund_amount_vnd = due.amount_due_vnd
    else:
        if body.decision not in {"approve", "reject"} or order.status != "delivered":
            raise conflict("case_decision_not_allowed", "Decide an open return on a delivered order.")
        case.status = "approved" if body.decision == "approve" else "rejected"
    case.decision, case.decision_actor_id, case.decision_reason, case.decided_at = (
        body.decision, actor.user_id, body.reason, now)
    record_audit(session, actor.user_id, "order.case_decided", "order_case", case.id,
                 decision=body.decision, shop_order_id=order.id)
    notify_buyer(session, order, "case_decided", case_id=case.id,
                 key=f"case:{case.id}:decision:{case.status}")
    if case.kind == "delivery_issue" or is_admin:
        notify_sellers(session, order, "case_decided", case_id=case.id,
                       key=f"case:{case.id}:decision:{case.status}")
    session.commit()
    return _view(session, case, order)


def mark_returned(session: Session, actor: CurrentUser, case_id: int,
                  shop_id: int | None = None) -> OrderCaseOut:
    case, order = _lock_case(session, actor, case_id, shop_id)
    if case.kind == "delivery_issue" and not (actor.role == "admin" and shop_id is None):
        raise conflict("case_action_not_allowed", "Admin handles parcels from delivery disputes.")
    if case.stock_restored_at is not None:
        session.rollback()
        return _view(session, case, order)
    if not ((case.kind == "return_request" and case.status == "approved") or
            (case.kind == "delivery_issue" and case.decision == "cancel_delivery")):
        raise conflict("case_action_not_allowed", "The return has not been approved or cancelled.")
    if not order_queries.restore_order_stock(session, order_queries.order_items(session, order.id)):
        raise conflict("inventory_capacity_exceeded", "Restoring stock would exceed inventory capacity.")
    now = session.scalar(select(func.clock_timestamp()))
    case.returned_at = case.stock_restored_at = now
    if case.kind == "return_request":
        if session.get(Checkout, order.checkout_id).payment_method == "vnpay":
            amount = session.get(VnpayOrderAmount, order.id)
            if amount is None:
                raise RuntimeError("VNPay order is missing its payment amount")
            case.refund_amount_vnd, case.status = amount.amount_vnd, "refund_pending"
            session.add(VnpayRefund(checkout_id=order.checkout_id, shop_order_id=order.id,
                                    request_id=uuid4().hex, amount_vnd=amount.amount_vnd))
        else:
            due = session.scalar(select(CodOrderPayment).where(CodOrderPayment.shop_order_id == order.id)
                                 .with_for_update())
            if due.collection_status == "pending_collection":
                due.collection_status = "voided"
                case.status = "returned"
            else:
                case.refund_amount_vnd = due.amount_due_vnd
                case.status = "refund_pending"
    record_audit(session, actor.user_id, "order.return_received", "order_case", case.id,
                 shop_order_id=order.id)
    notify_buyer(session, order, "return_received", case_id=case.id, key=f"case:{case.id}:returned")
    session.commit()
    return _view(session, case, order)


def record_refund(session: Session, actor: CurrentUser, case_id: int, body: RefundRecord,
                  shop_id: int | None = None) -> OrderCaseOut:
    case, order = _lock_case(session, actor, case_id, shop_id)
    if session.get(Checkout, order.checkout_id).payment_method == "vnpay":
        raise conflict("refund_not_allowed", "VNPay refunds are confirmed through the sandbox gateway.")
    if case.kind == "delivery_issue" and not (actor.role == "admin" and shop_id is None):
        raise conflict("refund_not_allowed", "Admin handles refunds from delivery disputes.")
    if case.status == "refunded":
        if case.refund_reference != body.refund_reference:
            raise conflict("refund_reference_conflict", "This refund has a different reference.")
        session.rollback()
        return _view(session, case, order)
    if case.status != "refund_pending":
        raise conflict("refund_not_allowed", "There is no verified refund amount for this case.")
    now = session.scalar(select(func.clock_timestamp()))
    case.status, case.refunded_at = "refunded", now
    case.refund_reference, case.refund_actor_id = body.refund_reference, actor.user_id
    record_audit(session, actor.user_id, "order.refund_recorded", "order_case", case.id,
                 shop_order_id=order.id, amount_vnd=case.refund_amount_vnd)
    notify_buyer(session, order, "refund_recorded", case_id=case.id, key=f"case:{case.id}:refunded")
    session.commit()
    return _view(session, case, order)
