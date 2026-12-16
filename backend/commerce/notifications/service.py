from datetime import UTC

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.commerce.accounts.models import User
from backend.commerce.catalog.models import ShopMember
from backend.commerce.orders.models import Checkout, ShopOrder

from .models import UserNotification
from .schemas import NotificationOut, NotificationPage


def notify_users(session: Session, user_ids: list[int], kind: str, order_id: int, shop_id: int,
                 *, case_id: int | None = None, key: str | None = None, audience: str = "buyer") -> None:
    event_key = key or f"order:{order_id}:{kind}"
    for user_id in set(user_ids):
        statement = insert(UserNotification).values(
            user_id=user_id, event_key=event_key, kind=kind, audience=audience, shop_order_id=order_id,
            shop_id=shop_id, case_id=case_id)
        session.execute(statement.on_conflict_do_nothing(
            index_elements=[UserNotification.user_id, UserNotification.event_key]))


def notify_buyer(session: Session, order: ShopOrder, kind: str,
                 *, case_id: int | None = None, key: str | None = None) -> None:
    buyer_id = session.scalar(select(Checkout.buyer_id).where(Checkout.id == order.checkout_id))
    notify_users(session, [buyer_id], kind, order.id, order.shop_id, case_id=case_id, key=key)


def notify_sellers(session: Session, order: ShopOrder, kind: str,
                   *, case_id: int | None = None, key: str | None = None) -> None:
    seller_ids = session.scalars(select(ShopMember.user_id).where(ShopMember.shop_id == order.shop_id)).all()
    notify_users(session, seller_ids, kind, order.id, order.shop_id, case_id=case_id, key=key,
                 audience="seller")


def notify_admins(session: Session, order: ShopOrder, kind: str,
                  *, case_id: int | None = None, key: str | None = None) -> None:
    admin_ids = session.scalars(select(User.id).where(User.role == "admin")).all()
    notify_users(session, admin_ids, kind, order.id, order.shop_id, case_id=case_id, key=key,
                 audience="admin")


def _view(row: UserNotification) -> NotificationOut:
    return NotificationOut(
        id=str(row.id), kind=row.kind, audience=row.audience,
        order_id=str(row.shop_order_id), shop_id=str(row.shop_id),
        case_id=str(row.case_id) if row.case_id is not None else None,
        created_at=row.created_at.astimezone(UTC),
        read_at=row.read_at.astimezone(UTC) if row.read_at is not None else None,
    )


def list_notifications(session: Session, user_id: int, limit: int,
                       before_id: int | None) -> NotificationPage:
    query = select(UserNotification).where(UserNotification.user_id == user_id)
    if before_id is not None:
        query = query.where(UserNotification.id < before_id)
    rows = session.scalars(query.order_by(UserNotification.id.desc()).limit(limit + 1)).all()
    unread = session.scalar(select(func.count()).select_from(UserNotification).where(
        UserNotification.user_id == user_id, UserNotification.read_at.is_(None)))
    items = [_view(row) for row in rows[:limit]]
    return NotificationPage(items=items, unread_count=int(unread),
                            next_before_notification_id=items[-1].id if len(rows) > limit else None)


def mark_read(session: Session, user_id: int, notification_id: int) -> NotificationOut:
    row = session.scalar(select(UserNotification).where(
        UserNotification.id == notification_id, UserNotification.user_id == user_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Notification not found")
    if row.read_at is None:
        row.read_at = session.scalar(select(func.clock_timestamp()))
        session.commit()
    return _view(row)
