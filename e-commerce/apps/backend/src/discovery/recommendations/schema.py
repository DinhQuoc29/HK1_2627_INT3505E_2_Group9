"""Response chung cho danh sách gợi ý (trang chủ, sản phẩm tương tự)."""
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from discovery.popular.schema import PopularProductOut

FallbackReason = Literal["cold_start", "personalization_off", "guest", "model_error", "timeout", "stale_model"]


class RecommendationOut(BaseModel):
    request_id: uuid.UUID
    placement: Literal["home", "similar"]
    source: Literal["model", "popular"]
    fallback_reason: FallbackReason | None
    model_version: str | None
    items: list[PopularProductOut]
    computed_at: datetime | None
