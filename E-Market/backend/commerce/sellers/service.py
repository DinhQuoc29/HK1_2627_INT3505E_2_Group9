from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.errors import ApiError, conflict, precondition_failed
from backend.commerce.accounts.authentication import CurrentUser
from backend.commerce.audit import record_audit
from backend.commerce.catalog import management
from backend.commerce.catalog.models import Product, Shop
from backend.commerce.orders import queries as order_queries
from backend.commerce.orders.models import Checkout, CodOrderPayment, ShopOrder
from backend.commerce.orders.service import _delivery_snapshot, _purchased_item
from backend.commerce.notifications.service import notify_buyer

from . import queries
from .schemas import (
    ProductCreate, ProductPatch, SellerCodPayment, SellerOrderDetail,
    SellerOrderPage, SellerOrderSummary, SellerProduct,
    SellerProductPage, SellerShop, SellerShopCollection,
)


def _utc(value: datetime | None) -> datetime | None:
    return value.astimezone(UTC) if value is not None else None


def shop_view(shop: Shop) -> SellerShop:
    return SellerShop(id=str(shop.id), slug=shop.slug, name=shop.name, province_code=shop.province_code)


def my_shops(session: Session, seller: CurrentUser) -> SellerShopCollection:
    return SellerShopCollection(items=[shop_view(shop) for shop in queries.member_shops(session, seller.user_id)])


def require_shop(session: Session, seller: CurrentUser, shop_id: int) -> None:
    """Object-level authorization (OWASP API1): a seller acts only on shops they are a member of."""
    if session.get(Shop, shop_id) is None:
        raise HTTPException(404, "Shop not found")
    if not queries.is_member(session, seller.user_id, shop_id):
        raise HTTPException(403, "You do not manage this shop")


# Orders -----------------------------------------------------------------------------------------

def _order_summary(row) -> SellerOrderSummary:
    order, checkout, buyer_name, total, item_count, collection_status = row
    return SellerOrderSummary(
        order_id=str(order.id), checkout_id=str(checkout.id), status=order.status,
        payment_method=checkout.payment_method, collection_status=collection_status, buyer_name=buyer_name,
        placed_at=checkout.confirmed_at.astimezone(UTC), total_vnd=str(total), item_count=int(item_count),
    )


def list_orders(session: Session, seller: CurrentUser, shop_id: int, status: str | None, limit: int,
                before_order_id: int | None) -> SellerOrderPage:
    require_shop(session, seller, shop_id)
    rows = queries.list_shop_orders(session, shop_id, status, limit, before_order_id)
    items = [_order_summary(row) for row in rows[:limit]]
    return SellerOrderPage(items=items, next_before_order_id=items[-1].order_id if len(rows) > limit else None)


def get_order(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> SellerOrderDetail:
    require_shop(session, seller, shop_id)
    row = queries.load_shop_order(session, shop_id, order_id)
    if row is None:
        raise HTTPException(404, "Order not found")
    order, checkout = row[0], row[1]
    due = session.get(CodOrderPayment, order.id) if checkout.payment_method == "cod" else None
    return SellerOrderDetail(
        **_order_summary(row).model_dump(),
        delivery=_delivery_snapshot(checkout), confirmed_at=_utc(order.confirmed_at),
        dispatched_at=_utc(order.dispatched_at), delivered_at=_utc(order.delivered_at),
        cancelled_at=_utc(order.cancelled_at), carrier_name=order.carrier_name,
        tracking_number=order.tracking_number,
        cod_payment=SellerCodPayment(amount_due_vnd=str(due.amount_due_vnd),
                                     collection_status=due.collection_status,
                                     collected_at=_utc(due.collected_at),
                                     collection_reference=due.collection_reference) if due is not None else None,
        items=[_purchased_item(item) for item in order_queries.order_items(session, order.id)],
    )


def _lock_order(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> ShopOrder:
    require_shop(session, seller, shop_id)
    order = queries.lock_shop_order(session, shop_id, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    return order


def confirm_cod_order(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> SellerOrderDetail:
    order = _lock_order(session, seller, shop_id, order_id)
    checkout = session.get(Checkout, order.checkout_id)
    if checkout.payment_method != "cod":
        raise conflict("order_not_confirmable", "Only a COD order can be confirmed.")
    if order.status in {"confirmed", "shipping", "delivered"}:
        session.rollback()
        return get_order(session, seller, shop_id, order_id)
    if order.status != "placed":
        raise conflict("order_not_confirmable", "This order can no longer be confirmed.")
    order.status = "confirmed"
    order.confirmed_at = session.scalar(select(func.clock_timestamp()))
    record_audit(session, seller.user_id, "order.confirmed", "shop_order", order.id, shop_id=shop_id)
    notify_buyer(session, order, "order_confirmed")
    session.commit()
    return get_order(session, seller, shop_id, order_id)


def dispatch_order(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> SellerOrderDetail:
    """The row lock serializes dispatch with buyer cancellation (SPEC-17)."""
    order = _lock_order(session, seller, shop_id, order_id)
    checkout = session.get(Checkout, order.checkout_id)
    if order.status in {"shipping", "delivered", "completed"}:
        session.rollback()
        return get_order(session, seller, shop_id, order_id)
    if checkout.payment_method == "cod":
        if order.status != "confirmed":
            raise conflict("order_not_dispatchable", "Confirm the COD order before dispatching it.")
    elif order.status != "paid":
        raise conflict("order_not_dispatchable", "Only a paid order can be dispatched.")
    dispatched_at = session.scalar(select(func.clock_timestamp()))
    order.status, order.dispatched_at = "shipping", dispatched_at
    record_audit(session, seller.user_id, "order.dispatched", "shop_order", order.id, shop_id=shop_id)
    notify_buyer(session, order, "order_dispatched")
    session.commit()
    return get_order(session, seller, shop_id, order_id)


def deliver_order(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> SellerOrderDetail:
    """shipping -> completed. Recorded delivery makes the order items eligible for reviews."""
    order = _lock_order(session, seller, shop_id, order_id)
    if session.get(Checkout, order.checkout_id).payment_method in {"cod", "vnpay"}:
        raise conflict("buyer_confirmation_required", "The buyer confirms delivery for this order.")
    if order.status == "completed":
        session.rollback()
        return get_order(session, seller, shop_id, order_id)
    if order.status != "shipping":
        raise conflict("order_not_shipping", "Record dispatch before recording delivery.")
    delivered_at = session.scalar(select(func.clock_timestamp()))
    order.status, order.delivered_at = "completed", delivered_at
    record_audit(session, seller.user_id, "order.delivered", "shop_order", order.id, shop_id=shop_id)
    notify_buyer(session, order, "order_delivered")
    session.commit()
    return get_order(session, seller, shop_id, order_id)


def record_cod_collection(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> SellerOrderDetail:
    order = _lock_order(session, seller, shop_id, order_id)
    checkout = session.get(Checkout, order.checkout_id)
    if checkout.payment_method != "cod":
        raise conflict("collection_not_allowed", "Only COD orders have a collection record.")
    due = session.scalar(select(CodOrderPayment).where(CodOrderPayment.shop_order_id == order.id).with_for_update())
    if due is None:
        raise RuntimeError("COD order is missing its collection record")
    if due.collection_status == "collected":
        session.rollback()
        return get_order(session, seller, shop_id, order_id)
    if order.status not in {"shipping", "delivered"} or due.collection_status != "pending_collection":
        raise conflict("collection_not_allowed", "Dispatch the COD order before recording collection.")
    collected_at = session.scalar(select(func.clock_timestamp()))
    due.collection_status, due.collected_at = "collected", collected_at
    due.collection_actor_id = seller.user_id
    due.collection_reference = f"COD-{order.id}"
    record_audit(session, seller.user_id, "order.cod_collected", "shop_order", order.id,
                 shop_id=shop_id, amount_vnd=due.amount_due_vnd)
    notify_buyer(session, order, "cod_collected")
    session.commit()
    return get_order(session, seller, shop_id, order_id)


# Products ---------------------------------------------------------------------------------------

def _product_view(product: Product, category_slug: str, quantity: int | None, urls: list[str]) -> SellerProduct:
    return SellerProduct(
        id=str(product.id), shop_id=str(product.shop_id), name=product.name, brand=product.brand,
        description=product.description, category_slug=category_slug, unit_price_vnd=str(product.unit_price),
        stock_quantity=quantity or 0, status=product.status, moderated=product.moderated_at is not None,
        image_urls=urls, version=product.version,
    )


def list_products(session: Session, seller: CurrentUser, shop_id: int, status: str | None, limit: int,
                  before_product_id: int | None) -> SellerProductPage:
    require_shop(session, seller, shop_id)
    rows = queries.list_shop_products(session, shop_id, status, limit, before_product_id)[:limit + 1]
    page = rows[:limit]
    urls = queries.image_urls(session, [row[0].id for row in page])
    items = [_product_view(product, slug, quantity, urls[product.id]) for product, slug, quantity in page]
    return SellerProductPage(items=items, next_before_product_id=items[-1].id if len(rows) > limit else None)


def get_product(session: Session, seller: CurrentUser, shop_id: int, product_id: int) -> SellerProduct:
    require_shop(session, seller, shop_id)
    row = queries.load_shop_product(session, shop_id, product_id)
    if row is None:
        raise HTTPException(404, "Product not found")
    product, slug, quantity = row
    return _product_view(product, slug, quantity, queries.image_urls(session, [product.id])[product.id])


def create_product(session: Session, seller: CurrentUser, shop_id: int, body: ProductCreate) -> SellerProduct:
    require_shop(session, seller, shop_id)
    category = management.category_by_slug(session, body.category_slug)
    product = Product(
        shop_id=shop_id, category_id=category.id, name=body.name, brand=body.brand,
        description=body.description, unit_price=int(body.unit_price_vnd), status=body.status,
    )
    session.add(product)
    session.flush()
    management.set_stock(session, product.id, body.stock_quantity)
    management.replace_images(session, product.id, body.image_urls)
    session.flush()
    management.listing_event(session, product, "listing.created")
    record_audit(session, seller.user_id, "product.created", "product", product.id, shop_id=shop_id)
    session.commit()
    return get_product(session, seller, shop_id, product.id)


def update_product(session: Session, seller: CurrentUser, shop_id: int, product_id: int, body: ProductPatch,
                   if_match: int | None) -> SellerProduct:
    require_shop(session, seller, shop_id)
    product = management.lock_product(session, product_id, shop_id)
    if product is None:
        raise HTTPException(404, "Product not found")
    if if_match is not None and if_match != product.version:
        raise precondition_failed()
    changes = body.model_fields_set
    if body.status == "active" and product.moderated_at is not None:
        raise ApiError(409, "listing_under_moderation", "An admin withdrew this listing. Contact support to restore it.")
    if "category_slug" in changes:
        product.category_id = management.category_by_slug(session, body.category_slug).id
    for field, column in (("name", "name"), ("brand", "brand"), ("description", "description"),
                          ("status", "status")):
        if field in changes:
            setattr(product, column, getattr(body, field))
    if "unit_price_vnd" in changes:
        product.unit_price = int(body.unit_price_vnd)
    if "stock_quantity" in changes:
        management.set_stock(session, product.id, body.stock_quantity)
    if "image_urls" in changes:
        management.replace_images(session, product.id, body.image_urls)
    product.version += 1
    session.flush()
    management.listing_event(session, product, "listing.updated")
    record_audit(session, seller.user_id, "product.updated", "product", product.id, shop_id=shop_id,
                 fields=sorted(changes))
    session.commit()
    return get_product(session, seller, shop_id, product_id)


def withdraw_product(session: Session, seller: CurrentUser, shop_id: int, product_id: int) -> SellerProduct:
    require_shop(session, seller, shop_id)
    product = management.lock_product(session, product_id, shop_id)
    if product is None:
        raise HTTPException(404, "Product not found")
    if management.withdraw_product(session, product):
        record_audit(session, seller.user_id, "product.withdrawn", "product", product.id, shop_id=shop_id)
        session.commit()
    else:
        session.rollback()
    return get_product(session, seller, shop_id, product_id)
