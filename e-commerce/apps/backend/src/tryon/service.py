"""Nghiệp vụ AI Try-On: Hash chuẩn hóa -> Cache R2 ($0) -> Quota theo user -> Serverless GPU -> Fallback 2D."""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from accounts import repository as accounts_repo
from catalog.model import ProductStatus
from common.errors import ProblemError
from common.r2_storage import ObjectStorage, tryon_key
from config import Settings
from db import new_id
from time_utils import utcnow
from tryon import repository
from tryon.hasher import compute_bundle_hash, split_items
from tryon.mannequins import get_mannequin, list_mannequins_with_urls
from tryon.model import CutoutStatus, TryOnJob, TryOnJobStatus
from tryon.schema import (
    CreateTryOnJobRequest,
    CutoutAssetOut,
    CutoutBatchOut,
    MannequinListOut,
    MannequinOut,
    TryOnJobOut,
    TryOnQuotaOut,
    TryOnResolvedItemOut,
    WorkerCallbackRequest,
)
from tryon.vton_client import VtonWorkerClient

log = logging.getLogger("tryon")

LOCAL_TRYON_CACHE_DIR = Path(__file__).resolve().parents[2] / "var" / "tryon_cache"
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def get_local_cached_result_path(bundle_hash: str) -> Path | None:
    """Trả về đường dẫn file .webp đã lưu cục bộ theo bundle_hash (chỉ khi khớp 64 hex)."""
    clean = bundle_hash.strip().lower()
    if not _HEX64_RE.match(clean):
        return None
    target = LOCAL_TRYON_CACHE_DIR / f"{clean}.webp"
    return target if target.is_file() else None


def _mirror_result_if_no_r2(bundle_hash: str, remote_url: str, settings: Settings) -> str:
    """Khi chưa dùng Cloudflare R2, lưu bản sao WebP về backend local để trình duyệt tải cùng origin trong 2ms (không đánh thức GPU)."""
    if settings.r2_endpoint_url.strip():
        return remote_url
    if not remote_url.startswith(("http://", "https://")) or not _HEX64_RE.match(bundle_hash):
        return remote_url
    target = LOCAL_TRYON_CACHE_DIR / f"{bundle_hash}.webp"
    if target.is_file():
        return f"/api/v1/tryon/results/{bundle_hash}.webp"
    try:
        resp = httpx.get(remote_url, timeout=30.0, follow_redirects=True)
        resp.raise_for_status()
        if resp.content:
            LOCAL_TRYON_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            target.write_bytes(resp.content)
            return f"/api/v1/tryon/results/{bundle_hash}.webp"
    except Exception as exc:
        log.warning("tryon_local_mirror_failed bundle_hash=%s err=%s", bundle_hash, exc)
    return remote_url


def _utc_day_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    current = (now or utcnow()).astimezone(timezone.utc)
    start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def get_quota(s: Session, user_id: uuid.UUID, settings: Settings, *, now: datetime | None = None) -> TryOnQuotaOut:
    start, resets_at = _utc_day_bounds(now)
    limit = max(0, settings.tryon_daily_quota)
    used = repository.count_user_gpu_jobs_since(s, user_id, start)
    return TryOnQuotaOut(
        daily_limit=limit,
        used_today=used,
        remaining=max(0, limit - used),
        resets_at=resets_at,
    )


def list_mannequins(storage: ObjectStorage) -> MannequinListOut:
    return MannequinListOut(items=[MannequinOut(**m) for m in list_mannequins_with_urls(storage)])


def get_cutouts_batch(s: Session, product_ids: list[uuid.UUID]) -> CutoutBatchOut:
    deduped = list(dict.fromkeys(product_ids))
    assets = repository.get_cutouts_by_product_ids(s, deduped)
    items: list[CutoutAssetOut] = []
    for pid in deduped:
        asset = assets.get(pid)
        if asset is None:
            items.append(CutoutAssetOut(product_id=pid, status=CutoutStatus.PENDING.value, cutout_url=None, updated_at=None))
        else:
            items.append(
                CutoutAssetOut(
                    product_id=pid,
                    status=asset.status,
                    cutout_url=asset.cutout_url if asset.status == CutoutStatus.READY.value else None,
                    updated_at=asset.updated_at,
                )
            )
    return CutoutBatchOut(items=items)


def _job_out(job: TryOnJob, quota: TryOnQuotaOut) -> TryOnJobOut:
    return TryOnJobOut(
        id=job.id,
        status=job.status,
        cache_hit=job.cache_hit,
        fallback_to_2d=job.status == TryOnJobStatus.FAILED.value,
        bundle_hash=job.bundle_hash,
        mannequin_id=job.mannequin_id,
        result_url=job.result_url,
        wearable_items=[TryOnResolvedItemOut(**item) for item in (job.garment_items or [])],
        accessory_items=[TryOnResolvedItemOut(**item) for item in (job.accessory_items or [])],
        error_code=job.error_code,
        error_detail=job.error_detail,
        quota=quota,
        created_at=job.created_at,
        completed_at=job.completed_at,
    )


def _resolve_items(
    s: Session, raw_wearable: list[dict], raw_accessories: list[dict]
) -> tuple[list[dict], list[dict]]:
    all_ids = [uuid.UUID(item["product_id"]) for item in (*raw_wearable, *raw_accessories)]
    products, primary_images, cutouts = repository.load_products_with_images(s, all_ids)

    missing = [str(pid) for pid in all_ids if pid not in products]
    if missing:
        raise ProblemError(
            404,
            "product-not-found",
            "Một số sản phẩm trong bộ phối không tồn tại.",
            errors=[{"field": "items", "message": f"Không tìm thấy sản phẩm: {', '.join(missing)}"}],
        )

    inactive = [str(pid) for pid in all_ids if products[pid].status != ProductStatus.ACTIVE.value]
    if inactive:
        raise ProblemError(
            409,
            "product-unavailable",
            "Một số sản phẩm đã ngừng bán nên không thể mặc thử.",
            errors=[{"field": "items", "message": f"Sản phẩm ngừng bán: {', '.join(inactive)}"}],
        )

    no_image = [str(pid) for pid in all_ids if pid not in primary_images]
    if no_image:
        raise ProblemError(
            422,
            "product-image-missing",
            "Sản phẩm cần có ít nhất một ảnh đại diện để mặc thử.",
            errors=[{"field": "items", "message": f"Thiếu ảnh sản phẩm: {', '.join(no_image)}"}],
        )

    def _enrich(entries: list[dict]) -> list[dict]:
        enriched: list[dict] = []
        for item in entries:
            pid = uuid.UUID(item["product_id"])
            asset = cutouts.get(pid)
            cutout_url = asset.cutout_url if asset and asset.status == CutoutStatus.READY.value else None
            enriched.append(
                {
                    "product_id": str(pid),
                    "slot": item["slot"],
                    "cloth_type": item.get("cloth_type"),
                    "image_url": primary_images[pid],
                    "cutout_url": cutout_url,
                }
            )
        return enriched

    return _enrich(raw_wearable), _enrich(raw_accessories)


def create_tryon_job(
    s: Session,
    *,
    user_id: uuid.UUID,
    req: CreateTryOnJobRequest,
    settings: Settings,
    vton_client: VtonWorkerClient,
    callback_url: str | None = None,
) -> TryOnJobOut:
    if get_mannequin(req.mannequin_id) is None:
        raise ProblemError(422, "invalid-mannequin", "Người mẫu không tồn tại.")

    raw_wearable, raw_accessories = split_items([item.model_dump() for item in req.items])
    if not raw_wearable:
        raise ProblemError(
            422,
            "no-wearable-garments",
            "Chỉ hỗ trợ mặc thử AI cho quần/áo/váy; túi xách, giày và phụ kiện được hiển thị trực tiếp trên bảng phối 2D.",
            errors=[{"field": "items", "message": "Cần chọn ít nhất một món mặc lên thân (áo, quần hoặc váy)."}],
        )

    wearable_items, accessory_items = _resolve_items(s, raw_wearable, raw_accessories)
    bundle_hash = compute_bundle_hash(req.mannequin_id, wearable_items)

    # Bước 1: Kiểm tra Cache toàn cục trên R2 trước — Cache HIT trả ngay $0 và KHÔNG trừ quota user.
    cached = repository.get_cache(s, bundle_hash)
    if cached is not None:
        resolved_url = _mirror_result_if_no_r2(bundle_hash, cached.result_url, settings)
        if resolved_url != cached.result_url:
            cached.result_url = resolved_url
        repository.bump_cache_hit(s, cached)
        now = utcnow()
        job = repository.add_job(
            s,
            TryOnJob(
                id=new_id(),
                user_id=user_id,
                bundle_hash=bundle_hash,
                mannequin_id=req.mannequin_id,
                garment_items=wearable_items,
                accessory_items=accessory_items,
                status=TryOnJobStatus.COMPLETED.value,
                cache_hit=True,
                result_url=cached.result_url,
                completed_at=now,
            ),
        )
        s.refresh(job)
        quota = get_quota(s, user_id, settings, now=now)
        log.info("tryon_cache_hit user_id=%s bundle_hash=%s hit_count=%d", user_id, bundle_hash, cached.hit_count)
        return _job_out(job, quota)

    # Bước 2: Cache MISS -> khóa dòng user để tuần tự hóa request đồng thời, tránh vượt quota ngày.
    user = accounts_repo.get_user(s, user_id)
    if user is None:
        raise ProblemError(401, "unauthorized", "Tài khoản không tồn tại.")
    s.refresh(user, with_for_update=True)

    now = utcnow()
    quota = get_quota(s, user_id, settings, now=now)
    if quota.remaining <= 0:
        retry_after = max(1, int((quota.resets_at - now).total_seconds()))
        raise ProblemError(
            429,
            "tryon-quota-exceeded",
            f"Bạn đã dùng hết {quota.daily_limit} lượt mặc thử AI trong hôm nay. Bạn vẫn có thể tiếp tục đổi đồ miễn phí trên bảng phối 2D.",
            headers={"Retry-After": str(retry_after)},
        )

    # Bước 3: Ghi nhận job queued và đẩy sang Serverless GPU Worker (CatVTON trên Modal).
    job = repository.add_job(
        s,
        TryOnJob(
            id=new_id(),
            user_id=user_id,
            bundle_hash=bundle_hash,
            mannequin_id=req.mannequin_id,
            garment_items=wearable_items,
            accessory_items=accessory_items,
            status=TryOnJobStatus.QUEUED.value,
            cache_hit=False,
        ),
    )

    output_key = tryon_key(bundle_hash)
    dispatch = vton_client.submit(
        job_id=job.id,
        bundle_hash=bundle_hash,
        mannequin_id=req.mannequin_id,
        garment_items=wearable_items,
        output_r2_key=output_key,
        callback_url=callback_url,
    )

    if dispatch.status == TryOnJobStatus.COMPLETED.value and dispatch.result_url:
        finished_at = utcnow()
        final_url = _mirror_result_if_no_r2(bundle_hash, dispatch.result_url, settings)
        repository.upsert_cache(
            s,
            bundle_hash=bundle_hash,
            mannequin_id=req.mannequin_id,
            garment_items=wearable_items,
            result_r2_key=dispatch.result_r2_key or output_key,
            result_url=final_url,
        )
        job.status = TryOnJobStatus.COMPLETED.value
        job.result_url = final_url
        job.completed_at = finished_at
    elif dispatch.status == TryOnJobStatus.RUNNING.value:
        job.status = TryOnJobStatus.RUNNING.value
    else:
        # Lỗi GPU/timeout -> đánh dấu failed để tự động hoàn quota cho user và báo client fallback về 2D.
        job.status = TryOnJobStatus.FAILED.value
        job.error_code = dispatch.error_code or "worker_failed"
        job.error_detail = dispatch.error_detail or "Không thể tạo ảnh mặc thử lúc này."
        job.completed_at = utcnow()

    s.flush()
    s.refresh(job)
    updated_quota = get_quota(s, user_id, settings)
    log.info("tryon_dispatched user_id=%s job_id=%s status=%s", user_id, job.id, job.status)
    return _job_out(job, updated_quota)


def get_job_for_user(
    s: Session, *, user_id: uuid.UUID, job_id: uuid.UUID, settings: Settings
) -> TryOnJobOut:
    job = repository.get_job(s, job_id)
    if job is None:
        raise ProblemError(404, "tryon-job-not-found", "Không tìm thấy lượt mặc thử AI.")
    if job.user_id != user_id:
        raise ProblemError(403, "forbidden", "Bạn không có quyền xem lượt mặc thử của người khác.")
    quota = get_quota(s, user_id, settings)
    return _job_out(job, quota)


def handle_worker_callback(
    s: Session, *, payload: WorkerCallbackRequest, storage: ObjectStorage
) -> TryOnJob:
    """Callback nội bộ từ Modal CatVTON worker khi xử lý bất đồng bộ xong (idempotent)."""
    job = repository.get_job_for_update(s, payload.job_id)
    if job is None:
        raise ProblemError(404, "tryon-job-not-found", "Không tìm thấy job tương ứng.")

    if job.status == TryOnJobStatus.COMPLETED.value:
        return job

    now = utcnow()
    if payload.status == TryOnJobStatus.COMPLETED.value:
        r2_key = payload.result_r2_key or tryon_key(job.bundle_hash)
        result_url = payload.result_url or storage.public_url(r2_key)
        repository.upsert_cache(
            s,
            bundle_hash=job.bundle_hash,
            mannequin_id=job.mannequin_id,
            garment_items=job.garment_items,
            result_r2_key=r2_key,
            result_url=result_url,
        )
        job.status = TryOnJobStatus.COMPLETED.value
        job.result_url = result_url
        job.error_code = None
        job.error_detail = None
        job.completed_at = now
    else:
        job.status = TryOnJobStatus.FAILED.value
        job.error_code = payload.error_code or "worker_failed"
        job.error_detail = payload.error_detail or "Worker GPU xử lý thất bại."
        job.completed_at = now

    s.flush()
    s.refresh(job)
    log.info("tryon_callback_processed job_id=%s status=%s", job.id, job.status)
    return job
