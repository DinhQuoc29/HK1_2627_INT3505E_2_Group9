"""Hợp đồng HTTP & xử lý request cho CatVTON worker (khớp 100% apps/backend/src/tryon/vton_client.py).

Dùng chung cho:
1. Modal Serverless GPU (`modal_app.py`)
2. Local/Colab FastAPI server khi demo thử nghiệm qua Cloudflare Tunnel
"""
from __future__ import annotations

import hmac
import logging
from pathlib import Path
from typing import Callable

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from catvton_engine import TryOnEngine
from r2_uploader import IMMUTABLE_CACHE_CONTROL, ResultUploader

log = logging.getLogger("vton.worker")


class GarmentItemIn(BaseModel):
    product_id: str
    slot: str
    cloth_type: str
    image_url: str
    cutout_url: str | None = None


class TryOnRenderRequest(BaseModel):
    job_id: str
    bundle_hash: str = Field(min_length=64, max_length=64)
    mannequin_id: str
    garment_items: list[GarmentItemIn] = Field(min_length=1, max_length=4)
    output_r2_key: str
    callback_url: str | None = None


class TryOnRenderResponse(BaseModel):
    job_id: str
    status: str  # "completed" | "failed"
    result_r2_key: str | None = None
    result_url: str | None = None
    error_code: str | None = None
    error_detail: str | None = None


def download_garment_bytes(url: str, *, timeout: float = 15.0) -> bytes:
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return resp.content


def send_backend_callback(
    callback_url: str,
    *,
    webhook_secret: str,
    payload: dict,
    timeout: float = 10.0,
) -> None:
    headers = {"Content-Type": "application/json"}
    if webhook_secret:
        headers["X-Tryon-Webhook-Secret"] = webhook_secret
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(callback_url, json=payload, headers=headers)
        resp.raise_for_status()


def execute_render(
    req: TryOnRenderRequest,
    *,
    engine: TryOnEngine,
    uploader: ResultUploader,
    fetcher: Callable[[str], bytes] = download_garment_bytes,
    webhook_secret: str = "",
    callback_sender: Callable[..., None] = send_backend_callback,
) -> TryOnRenderResponse:
    """Thực thi 1 yêu cầu mặc thử: tải ảnh món đồ (ưu tiên cutout_url) -> chạy CatVTON -> upload WebP lên R2."""
    try:
        garments: list[tuple[str, bytes]] = []
        for item in req.garment_items:
            # Ưu tiên ảnh PNG tách nền sạch nếu đã có, fallback về ảnh gốc.
            source_url = item.cutout_url or item.image_url
            raw = fetcher(source_url)
            garments.append((item.cloth_type.strip().lower(), raw))

        webp_bytes = engine.render_outfit_webp(mannequin_id=req.mannequin_id, garments=garments)
        result_url = uploader.upload_webp(req.output_r2_key, webp_bytes)
        response = TryOnRenderResponse(
            job_id=req.job_id,
            status="completed",
            result_r2_key=req.output_r2_key,
            result_url=result_url,
        )
    except KeyError as exc:
        response = TryOnRenderResponse(
            job_id=req.job_id,
            status="failed",
            error_code="invalid_mannequin",
            error_detail=str(exc),
        )
    except Exception as exc:
        log.exception("vton_render_failed job_id=%s", req.job_id)
        response = TryOnRenderResponse(
            job_id=req.job_id,
            status="failed",
            error_code="vton_inference_failed",
            error_detail=str(exc)[:450],
        )

    if req.callback_url:
        try:
            callback_sender(
                req.callback_url,
                webhook_secret=webhook_secret,
                payload=response.model_dump(),
            )
        except Exception as exc:
            log.warning("vton_callback_failed job_id=%s err=%s", req.job_id, exc)

    return response


def verify_bearer(authorization: str | None, expected_token: str) -> None:
    expected = expected_token.strip()
    if not expected:
        return
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    provided = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid Bearer token")


def build_local_fastapi_app(
    *,
    engine: TryOnEngine,
    uploader: ResultUploader,
    worker_token: str = "",
    webhook_secret: str = "",
    fetcher: Callable[[str], bytes] = download_garment_bytes,
    callback_sender: Callable[..., None] = send_backend_callback,
    results_dir: Path | None = None,
    volume_reloader: Callable[[], None] | None = None,
) -> FastAPI:
    """FastAPI app dùng chung cho Modal Serverless GPU và dev local."""
    app = FastAPI(title="CatVTON Try-On Worker")

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    if results_dir is not None:
        root = Path(results_dir).resolve()

        @app.get("/results/{file_path:path}")
        def serve_result(file_path: str):
            target = (root / file_path.lstrip("/")).resolve()
            if not str(target).startswith(str(root)):
                raise HTTPException(status_code=400, detail="Invalid path")
            if not target.exists() and volume_reloader is not None:
                volume_reloader()
            if not target.exists() or not target.is_file():
                raise HTTPException(status_code=404, detail="Result not found")
            return FileResponse(
                target,
                media_type="image/webp",
                headers={"Cache-Control": IMMUTABLE_CACHE_CONTROL},
            )

    @app.post("/render", response_model=TryOnRenderResponse)
    def render(body: TryOnRenderRequest, authorization: str | None = Header(default=None)):
        verify_bearer(authorization, worker_token)
        return execute_render(
            body,
            engine=engine,
            uploader=uploader,
            fetcher=fetcher,
            webhook_secret=webhook_secret,
            callback_sender=callback_sender,
        )

    return app
