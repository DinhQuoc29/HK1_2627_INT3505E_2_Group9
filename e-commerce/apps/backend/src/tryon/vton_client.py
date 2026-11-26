"""Client gọi Serverless GPU Worker (CatVTON trên Modal) kèm timeout và fallback an toàn."""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Protocol

import httpx

from config import Settings

log = logging.getLogger("tryon")


@dataclass(frozen=True)
class VtonDispatchResult:
    status: str  # "running" | "completed" | "failed"
    result_r2_key: str | None = None
    result_url: str | None = None
    error_code: str | None = None
    error_detail: str | None = None


class VtonWorkerClient(Protocol):
    def submit(
        self,
        *,
        job_id: uuid.UUID,
        bundle_hash: str,
        mannequin_id: str,
        garment_items: list[dict],
        output_r2_key: str,
        callback_url: str | None = None,
    ) -> VtonDispatchResult: ...


class DisabledVtonWorkerClient:
    """Dùng khi chưa cấu hình TRYON_WORKER_URL: báo worker_unavailable để UI fallback mượt về 2D."""

    def submit(self, **kwargs) -> VtonDispatchResult:
        return VtonDispatchResult(
            status="failed",
            error_code="worker_unavailable",
            error_detail="Dịch vụ AI Try-On GPU chưa được kích hoạt; hệ thống giữ nguyên bảng phối 2D.",
        )


class HttpVtonWorkerClient:
    """Gọi Modal CatVTON Webhook qua HTTPS (hỗ trợ cả trả kết quả ngay lẫn chạy nền + callback)."""

    def __init__(self, *, worker_url: str, worker_token: str = "", timeout_seconds: float = 25.0):
        self._worker_url = worker_url.strip()
        self._worker_token = worker_token.strip()
        self._timeout = timeout_seconds

    def submit(
        self,
        *,
        job_id: uuid.UUID,
        bundle_hash: str,
        mannequin_id: str,
        garment_items: list[dict],
        output_r2_key: str,
        callback_url: str | None = None,
    ) -> VtonDispatchResult:
        headers = {"Content-Type": "application/json"}
        if self._worker_token:
            headers["Authorization"] = f"Bearer {self._worker_token}"
        payload = {
            "job_id": str(job_id),
            "bundle_hash": bundle_hash,
            "mannequin_id": mannequin_id,
            "garment_items": garment_items,
            "output_r2_key": output_r2_key,
            "callback_url": callback_url,
        }
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(self._worker_url, json=payload, headers=headers)
        except httpx.TimeoutException:
            log.warning("vton_worker_timeout job_id=%s bundle_hash=%s", job_id, bundle_hash)
            return VtonDispatchResult(
                status="failed",
                error_code="worker_timeout",
                error_detail="Worker GPU phản hồi quá thời gian quy định; vui lòng tiếp tục dùng bảng phối 2D.",
            )
        except httpx.HTTPError as exc:
            log.warning("vton_worker_network_error job_id=%s err=%s", job_id, exc)
            return VtonDispatchResult(
                status="failed",
                error_code="worker_unreachable",
                error_detail="Không thể kết nối tới worker GPU; hệ thống giữ nguyên bảng phối 2D.",
            )

        if resp.status_code not in (200, 202):
            log.warning("vton_worker_http_error job_id=%s status=%d", job_id, resp.status_code)
            return VtonDispatchResult(
                status="failed",
                error_code="worker_error",
                error_detail=f"Worker GPU trả lỗi HTTP {resp.status_code}.",
            )

        try:
            data = resp.json()
        except ValueError:
            return VtonDispatchResult(
                status="failed",
                error_code="worker_invalid_response",
                error_detail="Phản hồi từ worker GPU không phải JSON hợp lệ.",
            )

        status = str(data.get("status", "")).lower()
        if status == "completed" and data.get("result_url"):
            return VtonDispatchResult(
                status="completed",
                result_r2_key=data.get("result_r2_key") or output_r2_key,
                result_url=str(data["result_url"]),
            )
        if status in ("queued", "running", "accepted") or resp.status_code == 202:
            return VtonDispatchResult(status="running")
        return VtonDispatchResult(
            status="failed",
            error_code=str(data.get("error_code") or "worker_failed"),
            error_detail=str(data.get("error_detail") or "Worker GPU không thể tạo ảnh cho bộ đồ này."),
        )


def build_vton_client(settings: Settings) -> VtonWorkerClient:
    if not settings.tryon_worker_url.strip():
        return DisabledVtonWorkerClient()
    return HttpVtonWorkerClient(
        worker_url=settings.tryon_worker_url,
        worker_token=settings.tryon_worker_token,
        timeout_seconds=settings.tryon_worker_timeout_seconds,
    )
