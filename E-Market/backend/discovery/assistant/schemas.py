from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from backend.commerce.catalog.schemas import PositiveDecimal, ProductSummary
from backend.commerce.orders.schemas import validate_bigint
from backend.discovery.search.schemas import MAX_BIGINT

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


def strip_title(value: str) -> str:
    cleaned = value.strip()
    if not cleaned or "\x00" in cleaned:
        raise ValueError("Enter a chat name")
    return cleaned


class RenameSession(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, Field(min_length=1, max_length=60), AfterValidator(strip_title)]


class Suggestion(BaseModel):
    product: ProductSummary
    reasons: list[str]


BriefText = Annotated[str, Field(min_length=1, max_length=160)]
Budget = Annotated[int, Field(ge=1, le=MAX_BIGINT)]
OutfitOption = Literal["A", "B"]


class OutfitBrief(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    occasion: BriefText | None
    activities: BriefText | None
    climate: BriefText | None
    style: BriefText | None
    owned: Annotated[list[BriefText], Field(max_length=5)]
    total_budget_vnd: Budget | None


class OutfitPiece(BaseModel):
    role: str
    product: ProductSummary
    note: str | None = None


class Outfit(BaseModel):
    option: OutfitOption
    title: str
    pieces: list[OutfitPiece]
    subtotal_vnd: Annotated[str, Field(pattern=r"^(0|[1-9][0-9]*)$")]
    missing: list[str]


class AssistantReply(BaseModel):
    message: str
    needs_clarification: bool = False
    query: str | None = None
    max_price_vnd: PositiveDecimal | None = None
    suggestions: list[Suggestion] = Field(default_factory=list)
    interpreter: Literal["llm"] = "llm"
    outfit_brief: OutfitBrief | None = None
    outfits: list[Outfit] = Field(default_factory=list)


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
