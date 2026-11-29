import uuid
from datetime import datetime

from pydantic import BaseModel


class ProductReviewPreview(BaseModel):
    id: uuid.UUID
    author_name: str
    rating: int
    content: str | None
    created_at: datetime


class ProductReviewSummary(BaseModel):
    average: float | None
    count: int
    recent: list[ProductReviewPreview]


from typing import Literal  # noqa: E402

from pydantic import ConfigDict, Field, model_validator  # noqa: E402


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=1, le=5, strict=True)
    content: str | None = Field(None, max_length=2000)


class ReviewUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int | None = Field(None, ge=1, le=5, strict=True)
    content: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def _not_empty(self):
        if not self.model_fields_set:
            raise ValueError("Cần ít nhất một trường rating hoặc content.")
        if "rating" in self.model_fields_set and self.rating is None:
            raise ValueError("rating không được null.")
        return self


class ReviewVisibilityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["visible", "hidden"]


class ReviewAuthor(BaseModel):
    full_name: str


class ReviewOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    order_item_id: uuid.UUID
    author: ReviewAuthor
    rating: int
    content: str | None
    status: Literal["visible", "hidden"]
    created_at: datetime
    updated_at: datetime


class ReviewPage(BaseModel):
    items: list[ReviewOut]
    next_cursor: str | None
