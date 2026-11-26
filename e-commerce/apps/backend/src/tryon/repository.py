"""Truy cập dữ liệu của module Try-On (product_cutout_assets, tryon_bundle_cache, tryon_jobs)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from catalog.model import Product, ProductImage
from time_utils import utcnow
from tryon.model import CutoutStatus, ProductCutoutAsset, TryOnBundleCache, TryOnJob, TryOnJobStatus


def get_cache(s: Session, bundle_hash: str) -> TryOnBundleCache | None:
    return s.get(TryOnBundleCache, bundle_hash)


def bump_cache_hit(s: Session, entry: TryOnBundleCache) -> TryOnBundleCache:
    entry.hit_count += 1
    entry.last_hit_at = utcnow()
    s.flush()
    return entry


def upsert_cache(
    s: Session,
    *,
    bundle_hash: str,
    mannequin_id: str,
    garment_items: list[dict],
    result_r2_key: str,
    result_url: str,
) -> TryOnBundleCache:
    existing = s.get(TryOnBundleCache, bundle_hash)
    if existing is not None:
        existing.result_r2_key = result_r2_key
        existing.result_url = result_url
        existing.hit_count += 1
        existing.last_hit_at = utcnow()
        s.flush()
        return existing
    entry = TryOnBundleCache(
        bundle_hash=bundle_hash,
        mannequin_id=mannequin_id,
        garment_items=garment_items,
        result_r2_key=result_r2_key,
        result_url=result_url,
        hit_count=1,
        last_hit_at=utcnow(),
    )
    s.add(entry)
    s.flush()
    return entry


def add_job(s: Session, job: TryOnJob) -> TryOnJob:
    s.add(job)
    s.flush()
    return job


def get_job(s: Session, job_id: uuid.UUID) -> TryOnJob | None:
    return s.get(TryOnJob, job_id)


def get_job_for_update(s: Session, job_id: uuid.UUID) -> TryOnJob | None:
    return s.scalar(select(TryOnJob).where(TryOnJob.id == job_id).with_for_update())


def count_user_gpu_jobs_since(s: Session, user_id: uuid.UUID, since: datetime) -> int:
    """Đếm số job thực sự tiêu tốn GPU (cache_hit = False và không failed) từ đầu ngày UTC."""
    stmt = select(func.count(TryOnJob.id)).where(
        TryOnJob.user_id == user_id,
        TryOnJob.created_at >= since,
        TryOnJob.cache_hit.is_(False),
        TryOnJob.status != TryOnJobStatus.FAILED.value,
    )
    return int(s.scalar(stmt) or 0)


def get_cutouts_by_product_ids(s: Session, product_ids: list[uuid.UUID]) -> dict[uuid.UUID, ProductCutoutAsset]:
    if not product_ids:
        return {}
    rows = s.scalars(
        select(ProductCutoutAsset).where(ProductCutoutAsset.product_id.in_(product_ids))
    ).all()
    return {row.product_id: row for row in rows}


def upsert_cutout_asset(
    s: Session,
    *,
    product_id: uuid.UUID,
    source_image_hash: str,
    cutout_r2_key: str,
    cutout_url: str,
    status: str = CutoutStatus.READY.value,
    error_code: str | None = None,
) -> ProductCutoutAsset:
    asset = s.get(ProductCutoutAsset, product_id)
    if asset is None:
        asset = ProductCutoutAsset(
            product_id=product_id,
            source_image_hash=source_image_hash,
            cutout_r2_key=cutout_r2_key,
            cutout_url=cutout_url,
            status=status,
            error_code=error_code,
        )
        s.add(asset)
    else:
        asset.source_image_hash = source_image_hash
        asset.cutout_r2_key = cutout_r2_key
        asset.cutout_url = cutout_url
        asset.status = status
        asset.error_code = error_code
    s.flush()
    return asset


def load_products_with_images(
    s: Session, product_ids: list[uuid.UUID]
) -> tuple[dict[uuid.UUID, Product], dict[uuid.UUID, str], dict[uuid.UUID, ProductCutoutAsset]]:
    """Tải đồng thời products, ảnh đại diện (position nhỏ nhất) và ảnh PNG tách nền đã sẵn sàng."""
    if not product_ids:
        return {}, {}, {}
    products = {
        p.id: p for p in s.scalars(select(Product).where(Product.id.in_(product_ids))).all()
    }
    images_rows = s.scalars(
        select(ProductImage)
        .where(ProductImage.product_id.in_(product_ids))
        .order_by(ProductImage.product_id, ProductImage.position.asc())
    ).all()
    primary_images: dict[uuid.UUID, str] = {}
    for img in images_rows:
        primary_images.setdefault(img.product_id, img.url)
    cutouts = get_cutouts_by_product_ids(s, product_ids)
    return products, primary_images, cutouts
