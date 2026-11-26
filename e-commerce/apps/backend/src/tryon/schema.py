"""Schema (Pydantic v2) của module Try-On."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from tryon.hasher import ALL_SUPPORTED_SLOTS
from tryon.mannequins import MANNEQUIN_BY_ID


class TryOnItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: uuid.UUID
    slot: str

    @field_validator("slot", mode="before")
    @classmethod
    def _validate_slot(cls, value):
        if not isinstance(value, str):
            raise ValueError("Slot sản phẩm không hợp lệ.")
        slot = value.strip().lower()
        if slot not in ALL_SUPPORTED_SLOTS:
            raise ValueError(f"Slot '{slot}' không được hỗ trợ cho phối đồ / mặc thử.")
        return slot


class CreateTryOnJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mannequin_id: str
    items: list[TryOnItemIn] = Field(min_length=1, max_length=4)

    @field_validator("mannequin_id", mode="before")
    @classmethod
    def _validate_mannequin(cls, value):
        if not isinstance(value, str):
            raise ValueError("Mã người mẫu không hợp lệ.")
        mid = value.strip().lower()
        if mid not in MANNEQUIN_BY_ID:
            allowed = ", ".join(sorted(MANNEQUIN_BY_ID))
            raise ValueError(f"Người mẫu không tồn tại. Các lựa chọn hợp lệ: {allowed}.")
        return mid


class TryOnQuotaOut(BaseModel):
    daily_limit: int
    used_today: int
    remaining: int
    resets_at: datetime


class TryOnResolvedItemOut(BaseModel):
    product_id: uuid.UUID
    slot: str
    cloth_type: str | None = None
    image_url: str
    cutout_url: str | None = None


class TryOnJobOut(BaseModel):
    id: uuid.UUID
    status: Literal["queued", "running", "completed", "failed"]
    cache_hit: bool
    fallback_to_2d: bool
    bundle_hash: str
    mannequin_id: str
    result_url: str | None = None
    wearable_items: list[TryOnResolvedItemOut]
    accessory_items: list[TryOnResolvedItemOut]
    error_code: str | None = None
    error_detail: str | None = None
    quota: TryOnQuotaOut
    created_at: datetime
    completed_at: datetime | None = None


class MannequinOut(BaseModel):
    id: str
    name: str
    gender: Literal["female", "male"]
    style: str
    preview_url: str


class MannequinListOut(BaseModel):
    items: list[MannequinOut]


class CutoutAssetOut(BaseModel):
    product_id: uuid.UUID
    status: Literal["pending", "ready", "failed"]
    cutout_url: str | None = None
    updated_at: datetime | None = None


class CutoutBatchOut(BaseModel):
    items: list[CutoutAssetOut]


class WorkerCallbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: uuid.UUID
    status: Literal["completed", "failed"]
    result_r2_key: str | None = Field(default=None, max_length=255)
    result_url: str | None = Field(default=None, max_length=500)
    error_code: str | None = Field(default=None, max_length=64)
    error_detail: str | None = Field(default=None, max_length=500)
