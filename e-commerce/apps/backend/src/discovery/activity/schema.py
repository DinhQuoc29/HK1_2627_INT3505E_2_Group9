"""Sự kiện hành vi do client gửi (EVT-1). `purchase` chỉ do server ghi khi checkout thành công."""
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ClientEventType = Literal[
    "click", "product_view", "search", "filter", "impression", "view_review", "add_to_cart", "remove_from_cart",
]
Placement = Literal["home", "similar", "popular", "new_user", "search", "category", "cart", "product_detail", "other"]
PRODUCT_EVENTS = {"click", "product_view", "impression", "view_review", "add_to_cart", "remove_from_cart"}
MAX_BATCH = 50


class EventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_event_id: uuid.UUID
    event_type: ClientEventType
    occurred_at: datetime | None = None
    product_id: uuid.UUID | None = None
    category: str | None = Field(None, min_length=1, max_length=120)
    rec_request_id: uuid.UUID | None = None
    placement: Placement | None = None
    position: int | None = Field(None, ge=0, le=1000)
    search_query: str | None = Field(None, min_length=1, max_length=200)
    filters: dict | None = None
    dwell_ms: int | None = Field(None, ge=0, le=86_400_000)
    quantity: int | None = Field(None, ge=1, le=10_000)

    @model_validator(mode="after")
    def _shape(self):
        if self.event_type in PRODUCT_EVENTS and self.product_id is None:
            raise ValueError(f"Sự kiện {self.event_type} cần product_id.")
        if self.event_type == "search" and not self.search_query:
            raise ValueError("Sự kiện search cần search_query.")
        if self.event_type == "filter" and self.category is None and not self.filters:
            raise ValueError("Sự kiện filter cần category hoặc filters.")
        if self.event_type in ("add_to_cart", "remove_from_cart") and self.quantity is None:
            raise ValueError(f"Sự kiện {self.event_type} cần quantity.")
        if self.dwell_ms is not None and self.event_type != "product_view":
            raise ValueError("dwell_ms chỉ dùng cho product_view.")
        return self


class EventBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[EventIn] = Field(min_length=1, max_length=MAX_BATCH)


class EventBatchResult(BaseModel):
    received: int
    stored: int
    personalization_enabled: bool | None
