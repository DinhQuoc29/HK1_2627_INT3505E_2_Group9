"""Entity SQLAlchemy của module Try-On (khớp migration 006_outfit_tryon_and_cutouts.sql)."""
from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from db import Base, CreatedAtMixin, TimestampMixin, new_id

# Dùng JSONB trên PostgreSQL và fallback về JSON chuẩn khi chạy unit test trên SQLite in-memory.
_JSONB = JSON().with_variant(JSONB(), "postgresql")


class CutoutStatus(str, Enum):
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class TryOnJobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ProductCutoutAsset(Base, TimestampMixin):
    """Ảnh PNG tách nền xử lý 1 lần cho mỗi sản phẩm, phục vụ bảng phối 2D ở client ($0)."""

    __tablename__ = "product_cutout_assets"
    __table_args__ = (
        CheckConstraint("status IN ('pending','ready','failed')", name="ck_product_cutout_assets_status"),
        Index("ix_product_cutout_assets_status", "status", "updated_at"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    source_image_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    cutout_r2_key: Mapped[str] = mapped_column(String(255), nullable=False)
    cutout_url: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default=CutoutStatus.PENDING.value, server_default=CutoutStatus.PENDING.value
    )
    error_code: Mapped[str | None] = mapped_column(String(64))


class TryOnBundleCache(Base, CreatedAtMixin):
    """Cache toàn cục ảnh AI Try-On trên Cloudflare R2 ($0 cho mọi lượt xem trùng)."""

    __tablename__ = "tryon_bundle_cache"
    __table_args__ = (
        CheckConstraint("hit_count >= 1", name="ck_tryon_bundle_cache_hit_count"),
        Index("ix_tryon_bundle_cache_mannequin_hits", "mannequin_id", "hit_count"),
    )

    bundle_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    mannequin_id: Mapped[str] = mapped_column(String(64), nullable=False)
    garment_items: Mapped[list[dict]] = mapped_column(_JSONB, nullable=False)
    result_r2_key: Mapped[str] = mapped_column(String(255), nullable=False)
    result_url: Mapped[str] = mapped_column(String(500), nullable=False)
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    last_hit_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TryOnJob(Base, TimestampMixin):
    """Job bất đồng bộ khi user bấm 'Mặc thử AI' và làm nguồn tính quota GPU theo ngày."""

    __tablename__ = "tryon_jobs"
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','completed','failed')", name="ck_tryon_jobs_status"),
        CheckConstraint(
            "status <> 'completed' OR (result_url IS NOT NULL AND completed_at IS NOT NULL)",
            name="ck_tryon_jobs_completed_result",
        ),
        CheckConstraint(
            "status <> 'failed' OR completed_at IS NOT NULL",
            name="ck_tryon_jobs_failed_completed",
        ),
        Index(
            "ix_tryon_jobs_user_quota",
            "user_id",
            "created_at",
            postgresql_where=text("cache_hit = FALSE AND status <> 'failed'"),
        ),
        Index("ix_tryon_jobs_user_created", "user_id", "created_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    bundle_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    mannequin_id: Mapped[str] = mapped_column(String(64), nullable=False)
    garment_items: Mapped[list[dict]] = mapped_column(_JSONB, nullable=False)
    accessory_items: Mapped[list[dict]] = mapped_column(
        _JSONB, nullable=False, default=list, server_default="[]"
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default=TryOnJobStatus.QUEUED.value, server_default=TryOnJobStatus.QUEUED.value
    )
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    result_url: Mapped[str | None] = mapped_column(String(500))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_detail: Mapped[str | None] = mapped_column(String(500))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
