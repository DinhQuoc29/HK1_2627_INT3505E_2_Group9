from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints, model_validator

from backend.commerce.catalog.schemas import PositiveDecimal

CaseKind = Literal["delivery_issue", "return_request"]
CaseStatus = Literal[
    "open", "approved", "rejected", "resolved_delivered", "resolved_cancelled",
    "returned", "refund_pending", "refunded",
]
CaseReason = Literal["not_received", "damaged", "wrong_item", "not_as_described"]
ReasonText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=1000)]


class CaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: CaseKind
    reason: CaseReason
    details: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""

    @model_validator(mode="after")
    def validate_reason(self) -> Self:
        if self.kind == "delivery_issue" and self.reason != "not_received":
            raise ValueError("Delivery issues use reason not_received")
        if self.kind == "return_request" and self.reason not in {"damaged", "wrong_item", "not_as_described"}:
            raise ValueError("Choose a supported return reason")
        return self


class CaseDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject", "confirm_delivered", "cancel_delivery"]
    reason: ReasonText


class RefundRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refund_reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class OrderCaseOut(BaseModel):
    id: PositiveDecimal
    order_id: PositiveDecimal
    shop_id: PositiveDecimal
    payment_method: Literal["cod", "vnpay"]
    kind: CaseKind
    reason: CaseReason
    details: str
    status: CaseStatus
    created_at: AwareDatetime
    decided_at: AwareDatetime | None
    decision: str | None
    decision_reason: str | None
    returned_at: AwareDatetime | None
    stock_restored_at: AwareDatetime | None
    refund_amount_vnd: PositiveDecimal | None
    refunded_at: AwareDatetime | None
    refund_reference: str | None


class OrderCaseList(BaseModel):
    items: list[OrderCaseOut]


class AdminCasePage(OrderCaseList):
    next_before_case_id: PositiveDecimal | None
