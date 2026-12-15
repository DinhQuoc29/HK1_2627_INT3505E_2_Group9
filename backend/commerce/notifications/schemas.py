from typing import Literal

from pydantic import AwareDatetime, BaseModel

from backend.commerce.catalog.schemas import PositiveDecimal

NotificationKind = Literal[
    "order_placed", "order_confirmed", "order_dispatched", "order_delivered", "order_cancelled",
    "cod_collected", "case_opened", "case_decided", "return_received", "refund_recorded",
]


class NotificationOut(BaseModel):
    id: PositiveDecimal
    kind: NotificationKind
    audience: Literal["buyer", "seller", "admin"]
    order_id: PositiveDecimal
    shop_id: PositiveDecimal
    case_id: PositiveDecimal | None
    created_at: AwareDatetime
    read_at: AwareDatetime | None


class NotificationPage(BaseModel):
    items: list[NotificationOut]
    unread_count: int
    next_before_notification_id: PositiveDecimal | None
