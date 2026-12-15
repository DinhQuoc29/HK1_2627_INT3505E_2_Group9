from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from backend.commerce.catalog.schemas import PositiveDecimal, ProductSummary
from backend.commerce.orders.schemas import validate_bigint

ExchangeID = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]


class CreateSession(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID


def strip_message(value: str) -> str:
    cleaned = value.strip()
    if not cleaned or "\x00" in cleaned:
        raise ValueError("Enter a non-empty shopping message")
    return cleaned


class SendMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_message_id: UUID
    content: Annotated[str, Field(min_length=1, max_length=1000), AfterValidator(strip_message)]


class Suggestion(BaseModel):
    product: ProductSummary
    reasons: list[str]


class AssistantReply(BaseModel):
    message: str
    needs_clarification: bool = False
    query: str | None = None
    max_price_vnd: PositiveDecimal | None = None
    suggestions: list[Suggestion] = Field(default_factory=list)
    interpreter: Literal["llm"] = "llm"


class SessionSummary(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class SessionPage(BaseModel):
    items: list[SessionSummary]
    next_cursor: str | None


class ExchangeView(BaseModel):
    id: ExchangeID
    client_message_id: UUID
    content: str
    status: Literal["pending", "completed", "failed"]
    retry_at: datetime | None
    reply: AssistantReply | None
    created_at: datetime
    updated_at: datetime


class SessionDetail(BaseModel):
    session: SessionSummary
    exchanges: list[ExchangeView]
    next_before: ExchangeID | None
