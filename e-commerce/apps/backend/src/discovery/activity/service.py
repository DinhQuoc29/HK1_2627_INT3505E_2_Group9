"""Ghi behavior_events (append-only) và tôn trọng lựa chọn tắt cá nhân hóa (SPEC-10).

- Người dùng đã tắt cá nhân hóa: không lưu sự kiện nào gắn với tài khoản, kể cả từ thiết bị khác.
- Khách: lưu theo session_id (user_id NULL); sự kiện giỏ hàng cần tài khoản nên bị bỏ qua.
- Gửi lại cùng client_event_id không tạo bản trùng (ON CONFLICT DO NOTHING).
"""
import uuid
from datetime import timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from accounts.preferences import personalization_enabled
from catalog.model import Category
from discovery.activity.schema import EventIn
from orders.model import Order, OrderItem
from time_utils import utcnow

_MAX_CLOCK_SKEW = timedelta(minutes=5)
_MAX_AGE = timedelta(days=1)

_INSERT = text("""
    INSERT INTO behavior_events (client_event_id, event_type, user_id, session_id, product_id, category_id, order_id,
                                 rec_request_id, placement, position, search_query, filters, dwell_ms, quantity,
                                 unit_price, is_repeat, occurred_at)
    VALUES (:client_event_id, :event_type, :user_id, :session_id, :product_id, :category_id, :order_id,
            :rec_request_id, :placement, :position, :search_query, CAST(:filters AS JSONB), :dwell_ms, :quantity,
            :unit_price, :is_repeat, :occurred_at)
    ON CONFLICT (client_event_id) DO NOTHING
""")


def _occurred(value):
    now = utcnow()
    if value is None or value.tzinfo is None or value > now + _MAX_CLOCK_SKEW or value < now - _MAX_AGE:
        return now                       # giờ client lệch/giả: dùng giờ server
    return value


def record(s: Session, events: list[EventIn], *, user_id: uuid.UUID | None, session_id: uuid.UUID) -> tuple[int, bool | None]:
    """Trả (số sự kiện được lưu mới, trạng thái cá nhân hóa của người dùng hoặc None nếu là khách)."""
    import json

    enabled = None if user_id is None else personalization_enabled(s, user_id)
    if enabled is False:
        return 0, False
    slugs = {e.category for e in events if e.category}
    category_ids = dict(s.execute(select(Category.slug, Category.id).where(Category.slug.in_(slugs))).all()) if slugs else {}
    rows = []
    for e in events:
        if user_id is None and e.event_type in ("add_to_cart", "remove_from_cart"):
            continue
        category_id = category_ids.get(e.category) if e.category else None
        if e.event_type == "filter" and category_id is None and not e.filters:
            continue                     # slug không tồn tại và không có bộ lọc khác: không có gì để ghi
        rows.append({
            "client_event_id": e.client_event_id, "event_type": e.event_type, "user_id": user_id,
            "session_id": session_id, "product_id": e.product_id, "category_id": category_id, "order_id": None,
            "rec_request_id": e.rec_request_id, "placement": e.placement, "position": e.position,
            "search_query": e.search_query, "filters": json.dumps(e.filters) if e.filters else None,
            "dwell_ms": e.dwell_ms, "quantity": e.quantity, "unit_price": None, "is_repeat": None,
            "occurred_at": _occurred(e.occurred_at),
        })
    stored = 0
    for row in rows:
        stored += s.execute(_INSERT, row).rowcount
    return stored, enabled


def record_purchases(s: Session, buyer_id: uuid.UUID, orders: list[Order], session_id: uuid.UUID | None = None) -> int:
    """Server ghi sự kiện purchase sau checkout thành công (nếu người mua bật cá nhân hóa)."""
    if not personalization_enabled(s, buyer_id):
        return 0
    order_ids = [o.id for o in orders]
    bought_before = set(s.scalars(
        select(OrderItem.product_id).join(Order, Order.id == OrderItem.order_id)
        .where(Order.buyer_id == buyer_id, Order.id.not_in(order_ids))
    ))
    now = utcnow()
    stored = 0
    for order in orders:
        for item in order.items:
            stored += s.execute(_INSERT, {
                "client_event_id": uuid.uuid5(order.id, str(item.product_id)), "event_type": "purchase",
                "user_id": buyer_id, "session_id": session_id or buyer_id, "product_id": item.product_id,
                "category_id": None, "order_id": order.id, "rec_request_id": None, "placement": None,
                "position": None, "search_query": None, "filters": None, "dwell_ms": None,
                "quantity": item.quantity, "unit_price": item.unit_price,
                "is_repeat": item.product_id in bought_before, "occurred_at": now,
            }).rowcount
    return stored
