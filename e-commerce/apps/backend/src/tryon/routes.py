"""Endpoint Try-On (/api/v1): người mẫu, ảnh tách nền 2D, quota, tạo/poll job AI Try-On và webhook worker."""
from __future__ import annotations

import hmac
import uuid

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import FileResponse

from accounts.authentication import CurrentAuth, get_settings
from accounts.permissions import require_role
from common.errors import ProblemError
from config import Settings
from db import session_scope
from tryon import service
from tryon.model import TryOnJobStatus
from tryon.schema import (
    CreateTryOnJobRequest,
    CutoutBatchOut,
    MannequinListOut,
    TryOnJobOut,
    TryOnQuotaOut,
    WorkerCallbackRequest,
)

router = APIRouter(prefix="/api/v1", tags=["tryon"])


@router.get("/tryon/mannequins", response_model=MannequinListOut)
def list_mannequins(request: Request):
    """Danh sách 4 người mẫu chuẩn dùng cho AI Try-On."""
    return service.list_mannequins(request.app.state.r2_storage)


@router.get("/tryon/cutouts", response_model=CutoutBatchOut)
def get_cutout_assets(
    product_ids: str = Query(..., min_length=36, max_length=2000, description="Danh sách UUID sản phẩm, phân cách bằng dấu phẩy (tối đa 40)."),
):
    """Lấy hàng loạt URL ảnh PNG đã tách nền để hiển thị bảng phối đồ 2D ở client ($0)."""
    raw_parts = [p.strip() for p in product_ids.split(",") if p.strip()]
    if not raw_parts or len(raw_parts) > 40:
        raise ProblemError(
            422,
            "validation-error",
            "Dữ liệu gửi lên không hợp lệ.",
            errors=[{"field": "product_ids", "message": "Cần truyền từ 1 đến 40 mã sản phẩm hợp lệ."}],
        )
    try:
        parsed_ids = [uuid.UUID(part) for part in raw_parts]
    except ValueError:
        raise ProblemError(
            422,
            "validation-error",
            "Dữ liệu gửi lên không hợp lệ.",
            errors=[{"field": "product_ids", "message": "Danh sách chứa UUID sản phẩm không hợp lệ."}],
        )
    with session_scope() as s:
        return service.get_cutouts_batch(s, parsed_ids)


@router.get("/tryon/quota", response_model=TryOnQuotaOut)
def my_tryon_quota(
    response: Response,
    auth: CurrentAuth = Depends(require_role("buyer", "seller", "admin")),
    st: Settings = Depends(get_settings),
):
    """Xem số lượt AI Try-On còn lại trong ngày (lượt trùng cache R2 không bị trừ quota)."""
    with session_scope() as s:
        out = service.get_quota(s, auth.user.id, st)
    response.headers["Cache-Control"] = "no-store"
    return out


@router.post("/tryon/jobs", response_model=TryOnJobOut)
def create_tryon_job(
    body: CreateTryOnJobRequest,
    request: Request,
    response: Response,
    auth: CurrentAuth = Depends(require_role("buyer", "seller", "admin")),
    st: Settings = Depends(get_settings),
):
    """Bấm 'Mặc thử AI': trả 200 ngay nếu trúng Cache R2 ($0), 202 nếu đẩy sang Serverless GPU, 429 nếu hết quota."""
    callback_url = str(request.url_for("tryon_worker_callback")) if st.tryon_webhook_secret else None
    with session_scope() as s:
        out = service.create_tryon_job(
            s,
            user_id=auth.user.id,
            req=body,
            settings=st,
            vton_client=request.app.state.vton_client,
            callback_url=callback_url,
        )
    response.status_code = 202 if out.status in (TryOnJobStatus.QUEUED.value, TryOnJobStatus.RUNNING.value) else 200
    response.headers["Cache-Control"] = "no-store"
    return out


@router.get("/tryon/jobs/{job_id}", response_model=TryOnJobOut)
def get_tryon_job(
    job_id: uuid.UUID,
    response: Response,
    auth: CurrentAuth = Depends(require_role("buyer", "seller", "admin")),
    st: Settings = Depends(get_settings),
):
    """Kiểm tra trạng thái lượt mặc thử AI của người dùng hiện tại."""
    with session_scope() as s:
        out = service.get_job_for_user(s, user_id=auth.user.id, job_id=job_id, settings=st)
    response.headers["Cache-Control"] = "no-store"
    return out


@router.get("/tryon/results/{bundle_hash}.webp", include_in_schema=False)
def get_local_tryon_result(bundle_hash: str):
    """Phục vụ ảnh kết quả Try-On (.webp) đã cache cục bộ khi chạy dev chưa cấu hình Cloudflare R2."""
    path = service.get_local_cached_result_path(bundle_hash)
    if path is None:
        raise ProblemError(404, "tryon-result-not-found", "Không tìm thấy ảnh kết quả mặc thử.")
    return FileResponse(
        path,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.post("/tryon/internal/callback", status_code=200, name="tryon_worker_callback")
def worker_callback(
    body: WorkerCallbackRequest,
    request: Request,
    x_tryon_webhook_secret: str | None = Header(default=None, alias="X-Tryon-Webhook-Secret"),
    st: Settings = Depends(get_settings),
):
    """Webhook nội bộ nhận kết quả từ Modal CatVTON worker để cập nhật job và ghi cache R2."""
    expected = st.tryon_webhook_secret.strip()
    if not expected:
        raise ProblemError(503, "webhook-not-configured", "Webhook Try-On chưa được cấu hình.")
    if not x_tryon_webhook_secret or not hmac.compare_digest(x_tryon_webhook_secret, expected):
        raise ProblemError(401, "unauthorized", "Thiếu hoặc sai X-Tryon-Webhook-Secret.")
    with session_scope() as s:
        job = service.handle_worker_callback(s, payload=body, storage=request.app.state.r2_storage)
        return {"job_id": str(job.id), "status": job.status, "result_url": job.result_url}
