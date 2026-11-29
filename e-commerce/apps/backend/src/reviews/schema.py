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
