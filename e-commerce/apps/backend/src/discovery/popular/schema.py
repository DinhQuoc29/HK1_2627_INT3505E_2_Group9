"""Schema response cho danh sách Phổ biến / người mới."""
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from catalog.schema import CatalogProductCard


class PopularProductOut(CatalogProductCard):
    score: float


class RecommendationListOut(BaseModel):
    request_id: uuid.UUID
    placement: Literal["popular", "new_user"]
    items: list[PopularProductOut]
    computed_at: datetime | None
