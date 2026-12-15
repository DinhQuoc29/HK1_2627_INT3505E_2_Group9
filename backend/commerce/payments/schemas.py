from typing import Literal

from pydantic import AwareDatetime, BaseModel

from backend.commerce.catalog.schemas import PositiveDecimal


class VnpayIpnResponse(BaseModel):
    RspCode: str
    Message: str


class VnpayRefundOut(BaseModel):
    id: PositiveDecimal
    checkout_id: PositiveDecimal
    shop_order_id: PositiveDecimal | None
    request_id: str
    amount_vnd: PositiveDecimal
    status: Literal["pending", "sending", "confirmed", "failed", "needs_review"]
    created_at: AwareDatetime
    finalized_at: AwareDatetime | None
    response_code: str | None
    response_id: str | None


class VnpayRefundPage(BaseModel):
    items: list[VnpayRefundOut]
