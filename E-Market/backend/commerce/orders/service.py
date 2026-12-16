import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from itertools import groupby
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.commerce.accounts.authentication import CurrentBuyer
from backend.commerce.audit import record_audit
from backend.commerce.cases.models import OrderCase
from backend.commerce.cart import queries as cart_queries
from backend.commerce.cart.schemas import CartOut, CartShop
from backend.commerce.cart.service import cart_contents, lock_cart
from backend.commerce.catalog.models import Product, Shop
from backend.commerce.notifications.service import notify_sellers
from backend.commerce.payments import vnpay
from backend.messaging.outbox import append_event

from . import queries
from .models import (
    Checkout, CodOrderPayment, OrderItem, PaymentAllocation, ShopOrder,
    VnpayOrderAmount, VnpayPaymentIntent, VnpayRefund,
)
from .schemas import (
    MAX_AMOUNT, BuyerCodPayment, BuyerOrderAllocation, BuyerOrderDetail, BuyerOrderPage, BuyerOrderSummary,
    CheckoutCode, CheckoutConfirmation, CheckoutConflictOut, CheckoutReceipt, CodCheckoutReceipt, CodReceiptOrder,
    DeliveryAddress, OrderConflictCode, OrderConflictOut, ReceiptItem, ReceiptOrder, ReceiptPayment,
    VnpayCheckoutReceipt, VnpayReceiptOrder,
)


class CheckoutConflict(Exception):
    def __init__(self, code: CheckoutCode, detail: str, cart: CartOut | None = None):
        super().__init__(detail)
        self.body = CheckoutConflictOut(code=code, detail=detail, cart=cart)


class OrderConflict(Exception):
    def __init__(self, code: OrderConflictCode, detail: str):
        super().__init__(detail)
        self.body = OrderConflictOut(code=code, detail=detail)


def _fingerprint(body: CheckoutConfirmation) -> str:
    ordered = sorted(body.items, key=lambda item: int(item.product_id))
    canonical = {
        "items": [[item.product_id, item.quantity, item.unit_price_vnd] for item in ordered],
        "delivery": body.delivery.model_dump(mode="json", exclude_none=True),
        "payment_method": body.payment_method,
    }
    return sha256(json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _delivery_snapshot(checkout: Checkout) -> DeliveryAddress | None:
    if checkout.recipient_name is None:
        return None
    return DeliveryAddress(
        recipient_name=checkout.recipient_name, recipient_phone=checkout.recipient_phone,
        address_line=checkout.address_line, ward=checkout.ward, district=checkout.district,
        province_code=checkout.province_code, delivery_note=checkout.delivery_note,
    )


def get_checkout_receipt(session: Session, buyer_id: int, checkout_id: int) -> CheckoutReceipt | CodCheckoutReceipt | VnpayCheckoutReceipt:
    checkout = session.scalar(select(Checkout).where(Checkout.id == checkout_id, Checkout.buyer_id == buyer_id))
    if checkout is None:
        raise HTTPException(404, "Checkout not found")
    if checkout.payment_method == "vnpay":
        rows = queries.load_vnpay_receipt(session, buyer_id, checkout_id)
        if not rows:
            raise RuntimeError("VNPay checkout is missing intent or order records")
        intent = rows[0][4]
        orders = []
        for _, group in groupby(rows, key=lambda row: row[1].id):
            group_rows = list(group)
            order, amounts = group_rows[0][1:3]
            orders.append(VnpayReceiptOrder(
                shop_order_id=str(order.id), shop_id=str(order.shop_id), status=order.status,
                items_subtotal_vnd=str(amounts.items_subtotal_vnd),
                shipping_fee_vnd=str(amounts.shipping_fee_vnd), amount_vnd=str(amounts.amount_vnd),
                items=[_purchased_item(row[3]) for row in group_rows],
            ))
        return VnpayCheckoutReceipt(
            checkout_id=str(checkout.id), confirmed_at=checkout.confirmed_at.astimezone(UTC),
            intent_status=intent.status, amount_vnd=str(intent.amount_vnd),
            expires_at=intent.expires_at.astimezone(UTC),
            paid_at=intent.finalized_at.astimezone(UTC) if intent.status == "paid" else None,
            payment_url=intent.payment_url if intent.status == "pending" else None,
            delivery=_delivery_snapshot(checkout), orders=orders,
        )
    if checkout.payment_method == "cod":
        rows = queries.load_cod_receipt(session, buyer_id, checkout_id)
        if not rows:
            raise RuntimeError("COD checkout is missing order records")
        orders = []
        for _, group in groupby(rows, key=lambda row: row[1].id):
            items = []
            for _, order, due, item in group:
                items.append(_purchased_item(item))
            orders.append(CodReceiptOrder(
                shop_order_id=str(order.id), shop_id=str(order.shop_id), status=order.status,
                items_subtotal_vnd=str(due.items_subtotal_vnd), shipping_fee_vnd=str(due.shipping_fee_vnd),
                amount_due_vnd=str(due.amount_due_vnd), collection_status=due.collection_status, items=items,
            ))
        return CodCheckoutReceipt(
            checkout_id=str(checkout.id), confirmed_at=checkout.confirmed_at.astimezone(UTC),
            delivery=_delivery_snapshot(checkout), amount_due_vnd=str(sum(int(order.amount_due_vnd) for order in orders)),
            orders=orders,
        )
    rows = queries.load_receipt(session, buyer_id, checkout_id)
    if not rows:
        raise HTTPException(404, "Checkout not found")
    checkout, payment, _, _, _ = rows[0]
    orders = []
    for _, group in groupby(rows, key=lambda row: row[2].id):
        items = []
        for _, _, shop_order, allocation, item in group:
            items.append(_purchased_item(item))
        orders.append(ReceiptOrder(
            shop_order_id=str(shop_order.id), shop_id=str(shop_order.shop_id),
            allocation_vnd=str(allocation.amount), items=items,
        ))
    return CheckoutReceipt(
        checkout_id=str(checkout.id), confirmed_at=checkout.confirmed_at.astimezone(UTC),
        payment=ReceiptPayment(amount_vnd=str(payment.amount), paid_at=payment.paid_at.astimezone(UTC)),
        orders=orders, delivery=_delivery_snapshot(checkout),
    )


def confirm_checkout(session: Session, buyer: CurrentBuyer,
                     body: CheckoutConfirmation, ip_address: str = "127.0.0.1") -> tuple[CodCheckoutReceipt | VnpayCheckoutReceipt, bool]:
    fingerprint = _fingerprint(body)
    quantities = {int(item.product_id): item.quantity for item in body.items}
    prices = {int(item.product_id): int(item.unit_price_vnd) for item in body.items}
    lock_cart(session, buyer)
    existing = queries.find_confirmation(session, buyer.user_id, body.confirmation_key)
    if existing is not None:
        if existing.payment_method != body.payment_method or existing.confirmation_fingerprint != fingerprint:
            raise CheckoutConflict("confirmation_key_conflict", "This confirmation key was used for a different purchase.")
        return get_checkout_receipt(session, buyer.user_id, existing.id), False

    gateway = vnpay.settings() if body.payment_method == "vnpay" else None

    if cart_queries.cart_quantities(session, buyer.user_id) != quantities:
        raise CheckoutConflict("cart_changed", "Your cart changed. Review your updated cart.",
                               cart_contents(session, buyer.user_id))
    products, stock = queries.lock_checkout_products(session, sorted(quantities))
    if len(products) != len(quantities) or any(
        product.status != "active" or stock.get(product.id, 0) < quantities[product.id] for product in products
    ):
        raise CheckoutConflict("items_unavailable", "Some items can no longer be fulfilled.",
                               cart_contents(session, buyer.user_id))
    if any(product.unit_price != prices[product.id] for product in products):
        raise CheckoutConflict("price_changed", "Prices changed. Review the updated amounts and confirm again.",
                               cart_contents(session, buyer.user_id))

    shop_totals: dict[int, int] = defaultdict(int)
    for product in products:
        shop_totals[product.shop_id] += product.unit_price * quantities[product.id]
    quoted = {int(fee.shop_id): int(fee.shipping_fee_vnd) for fee in body.shipping_fees}
    shops = session.scalars(select(Shop).where(Shop.id.in_(shop_totals)).order_by(Shop.id)
                            .with_for_update(read=True)).all()
    shipping_fees = {shop.id: shop.cod_shipping_fee_vnd for shop in shops}
    if quoted != shipping_fees:
        raise CheckoutConflict("shipping_fee_changed", "Shipping fees changed. Review your updated cart.",
                               cart_contents(session, buyer.user_id))
    total = sum(shop_totals.values()) + sum(shipping_fees.values())
    if total > MAX_AMOUNT:
        raise CheckoutConflict("total_out_of_range", "Reduce the quantity or remove items before checking out.")
    if gateway is not None and total > 9_999_999_999:
        raise CheckoutConflict("total_out_of_range", "VNPay accepts at most 9,999,999,999 VND per payment.")

    for product in products:
        if not queries.deduct_stock(session, product.id, quantities[product.id]):
            raise RuntimeError("Locked stock failed its checkout update")
    checkout = Checkout(buyer_id=buyer.user_id, confirmation_key=body.confirmation_key,
                        confirmation_fingerprint=fingerprint, payment_method=body.payment_method,
                        **body.delivery.model_dump())
    session.add(checkout)
    session.flush()
    shop_orders = {shop_id: ShopOrder(checkout_id=checkout.id, shop_id=shop_id,
                                     status="placed" if body.payment_method == "cod" else "awaiting_payment")
                   for shop_id in sorted(shop_totals)}
    session.add_all(shop_orders.values())
    session.flush()
    _save_items(session, products, quantities, shop_orders)

    if gateway is not None:
        for shop_id, order in shop_orders.items():
            session.add(VnpayOrderAmount(shop_order_id=order.id, items_subtotal_vnd=shop_totals[shop_id],
                                         shipping_fee_vnd=shipping_fees[shop_id]))
        created_at = session.scalar(select(func.clock_timestamp()))
        expires_at = created_at + timedelta(minutes=30)
        txn_ref = uuid4().hex
        url = vnpay.payment_url(gateway, txn_ref, total, created_at, expires_at, ip_address)
        session.add(VnpayPaymentIntent(
            checkout_id=checkout.id, txn_ref=txn_ref, amount_vnd=total, payment_url=url,
            vnp_create_date=vnpay.vnp_date(created_at), created_at=created_at,
            expires_at=expires_at,
        ))
    else:
        for shop_id, order in shop_orders.items():
            session.add(CodOrderPayment(shop_order_id=order.id, items_subtotal_vnd=shop_totals[shop_id],
                                        shipping_fee_vnd=shipping_fees[shop_id]))
        for order in shop_orders.values():
            notify_sellers(session, order, "order_placed")
    cart_queries.clear_cart(session, buyer.user_id)
    session.flush()
    receipt = get_checkout_receipt(session, buyer.user_id, checkout.id)
    session.commit()
    return receipt, True


def _save_items(session: Session, products: list[Product], quantities: dict[int, int], shop_orders: dict[int, ShopOrder]):
    session.add_all(OrderItem(
        shop_order_id=shop_orders[product.shop_id].id, product_id=product.id, purchased_name=product.name,
        purchased_unit_price=product.unit_price, quantity=quantities[product.id],
    ) for product in products)
    session.flush()


def _purchased_item(item: OrderItem) -> ReceiptItem:
    return ReceiptItem(
        product_id=str(item.product_id), purchased_name=item.purchased_name,
        unit_price_vnd=str(item.purchased_unit_price), quantity=item.quantity,
        line_total_vnd=str(item.purchased_unit_price * item.quantity),
    )


def _utc(timestamp: datetime | None) -> datetime | None:
    return timestamp.astimezone(UTC) if timestamp is not None else None


def _order_summary(order: ShopOrder, checkout: Checkout, shop: Shop, allocation: PaymentAllocation | None,
                   cod_payment: CodOrderPayment | None) -> BuyerOrderSummary:
    return BuyerOrderSummary(
        order_id=str(order.id), checkout_id=str(checkout.id), status=order.status,
        shop=CartShop(id=str(shop.id), name=shop.name, province_code=shop.province_code),
        placed_at=checkout.confirmed_at.astimezone(UTC), payment_method=checkout.payment_method,
        allocation=BuyerOrderAllocation(amount_vnd=str(allocation.amount), reversed_at=_utc(allocation.reversed_at))
        if allocation is not None else None,
        cod_payment=BuyerCodPayment(items_subtotal_vnd=str(cod_payment.items_subtotal_vnd),
                                    shipping_fee_vnd=str(cod_payment.shipping_fee_vnd),
                                    amount_due_vnd=str(cod_payment.amount_due_vnd),
                                    collection_status=cod_payment.collection_status,
                                    collected_at=_utc(cod_payment.collected_at))
        if cod_payment is not None else None,
    )


def list_buyer_orders(session: Session, buyer_id: int, limit: int, before_order_id: int | None) -> BuyerOrderPage:
    rows = queries.list_buyer_orders(session, buyer_id, limit, before_order_id)
    items = [_order_summary(*row) for row in rows[:limit]]
    return BuyerOrderPage(items=items, next_before_order_id=items[-1].order_id if len(rows) > limit else None)


def get_buyer_order(session: Session, buyer_id: int, order_id: int) -> BuyerOrderDetail:
    rows = queries.load_buyer_order(session, buyer_id, order_id)
    if not rows:
        raise HTTPException(404, "Order not found")
    order, checkout, shop, allocation, cod_payment, _ = rows[0]
    return BuyerOrderDetail(
        **_order_summary(order, checkout, shop, allocation, cod_payment).model_dump(),
        delivery=_delivery_snapshot(checkout), confirmed_at=_utc(order.confirmed_at),
        dispatched_at=_utc(order.dispatched_at), delivered_at=_utc(order.delivered_at),
        cancelled_at=_utc(order.cancelled_at), carrier_name=order.carrier_name,
        tracking_number=order.tracking_number, items=[_purchased_item(row[5]) for row in rows],
    )


def confirm_buyer_receipt(session: Session, buyer: CurrentBuyer, order_id: int) -> BuyerOrderDetail:
    order = queries.lock_buyer_order(session, buyer.user_id, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    checkout = session.get(Checkout, order.checkout_id)
    if checkout.payment_method not in {"cod", "vnpay"}:
        raise OrderConflict("order_not_receivable", "This order cannot be confirmed by the buyer.")
    if order.status == "delivered":
        session.rollback()
        return get_buyer_order(session, buyer.user_id, order_id)
    if order.status != "shipping":
        raise OrderConflict("order_not_receivable", "The shop must dispatch this order first.")
    open_issue = session.scalar(select(OrderCase.id).where(OrderCase.shop_order_id == order.id,
                                                          OrderCase.kind == "delivery_issue",
                                                          OrderCase.status == "open"))
    if open_issue is not None:
        raise OrderConflict("order_not_receivable", "An open delivery issue needs admin review first.")
    if checkout.payment_method == "cod":
        collection_status = session.scalar(
            select(CodOrderPayment.collection_status).where(CodOrderPayment.shop_order_id == order.id)
        )
        if collection_status != "collected":
            raise OrderConflict("order_not_receivable", "The seller must record COD collection before you confirm receipt.")
    delivered_at = session.scalar(select(func.clock_timestamp()))
    order.status, order.delivered_at = "delivered", delivered_at
    record_audit(session, buyer.user_id, "order.receipt_confirmed", "shop_order", order.id,
                 shop_id=order.shop_id)
    notify_sellers(session, order, "order_delivered")
    session.commit()
    return get_buyer_order(session, buyer.user_id, order_id)


def cancel_buyer_order(session: Session, buyer: CurrentBuyer, order_id: int) -> BuyerOrderDetail:
    lock_cart(session, buyer)
    order = queries.lock_buyer_order(session, buyer.user_id, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    if order.status == "cancelled":
        return get_buyer_order(session, buyer.user_id, order_id)
    checkout = session.get(Checkout, order.checkout_id)
    if checkout.payment_method == "cod":
        if order.status not in {"placed", "confirmed"}:
            raise OrderConflict("order_not_cancellable", "This order can no longer be cancelled.")
        due = session.scalar(select(CodOrderPayment).where(CodOrderPayment.shop_order_id == order.id)
                             .with_for_update())
        if due is None or due.collection_status != "pending_collection":
            raise RuntimeError("COD order is missing an unpaid collection record")
        if not queries.restore_order_stock(session, queries.order_items(session, order.id)):
            raise OrderConflict("inventory_capacity_exceeded", "Restoring stock would exceed inventory capacity.")
        cancelled_at = session.scalar(select(func.clock_timestamp()))
        order.status, order.cancelled_at = "cancelled", cancelled_at
        due.collection_status = "voided"
        append_event(session, "order.cancelled", {"shop_order_id": order_id})
        notify_sellers(session, order, "order_cancelled")
        detail = get_buyer_order(session, buyer.user_id, order_id)
        session.commit()
        return detail
    if checkout.payment_method == "vnpay":
        if order.status != "paid" or order.dispatched_at is not None:
            raise OrderConflict("order_not_cancellable", "This order can no longer be cancelled.")
        allocation = queries.lock_order_allocation(session, order)
        intent = session.get(VnpayPaymentIntent, checkout.id)
        if (allocation is None or allocation.reversed_at is not None or intent is None or
                intent.status != "paid"):
            raise RuntimeError("Paid VNPay order is missing allocation or settled intent")
        amounts = session.get(VnpayOrderAmount, order.id)
        items = queries.order_items(session, order.id)
        subtotal = sum(item.purchased_unit_price * item.quantity for item in items)
        if amounts is None or subtotal != amounts.items_subtotal_vnd or allocation.amount != amounts.amount_vnd:
            raise RuntimeError("Paid VNPay order has incomplete purchase records")
        if not queries.restore_order_stock(session, items):
            raise OrderConflict("inventory_capacity_exceeded", "Restoring stock would exceed inventory capacity.")
        cancelled_at = session.scalar(select(func.clock_timestamp()))
        order.status, order.cancelled_at = "cancelled", cancelled_at
        session.add(VnpayRefund(checkout_id=checkout.id, shop_order_id=order.id,
                                request_id=uuid4().hex, amount_vnd=allocation.amount))
        append_event(session, "order.cancelled", {"shop_order_id": order_id})
        notify_sellers(session, order, "order_cancelled")
        detail = get_buyer_order(session, buyer.user_id, order_id)
        session.commit()
        return detail
    if order.status != "paid" or order.dispatched_at is not None:
        raise OrderConflict("order_not_cancellable", "This order can no longer be cancelled.")

    allocation = queries.lock_order_allocation(session, order)
    items = queries.order_items(session, order.id)
    purchased_amount = sum(item.purchased_unit_price * item.quantity for item in items)
    if allocation is None or allocation.reversed_at is not None or purchased_amount != allocation.amount:
        raise RuntimeError("Paid order is missing unreversed purchase records")
    if not queries.restore_order_stock(session, items):
        raise OrderConflict("inventory_capacity_exceeded", "Restoring stock would exceed inventory capacity.")

    cancelled_at = session.scalar(select(func.clock_timestamp()))
    order.status = "cancelled"
    order.cancelled_at = allocation.reversed_at = cancelled_at
    append_event(session, "order.cancelled", {"shop_order_id": order_id})
    notify_sellers(session, order, "order_cancelled")
    detail = get_buyer_order(session, buyer.user_id, order_id)
    session.commit()
    return detail
