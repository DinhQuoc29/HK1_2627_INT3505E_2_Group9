"""Lõi tách nền PNG 1 lần cho sản phẩm thời trang (phục vụ bảng phối 2D ở client = $0)."""
from __future__ import annotations

import hashlib
import io
import logging
from pathlib import Path
from typing import Callable, Protocol

from PIL import Image

log = logging.getLogger("cutout")

IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"

_REMBG_SESSIONS: dict[str, object] = {}


class CutoutUploader(Protocol):
    def upload_png(self, key: str, png_bytes: bytes) -> str: ...


def cutout_r2_key(product_id: str) -> str:
    return f"cutouts/{product_id}.png"


def compute_source_hash(data: bytes) -> str:
    """SHA-256 ảnh gốc (khớp cột product_cutout_assets.source_image_hash)."""
    return hashlib.sha256(data).hexdigest()


def _default_rembg_remove(image_bytes: bytes, model_name: str) -> bytes:
    try:
        from rembg import new_session, remove  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Cần cài đặt `rembg` và `onnxruntime` (pip install -r requirements.txt) để tách nền."
        ) from exc
    session = _REMBG_SESSIONS.get(model_name)
    if session is None:
        session = new_session(model_name)
        _REMBG_SESSIONS[model_name] = session
    out = remove(image_bytes, session=session)
    if isinstance(out, bytes):
        return out
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


def trim_and_pad_rgba(img: Image.Image, *, max_size: int = 768, pad_ratio: float = 0.04) -> Image.Image:
    """Cắt sát viền trong suốt thừa, thêm đệm nhẹ 4% và thu gọn cạnh dài tối đa `max_size`."""
    rgba = img.convert("RGBA")
    alpha = rgba.getchannel("A")
    bbox = alpha.getbbox()
    if bbox is not None:
        rgba = rgba.crop(bbox)
    w, h = rgba.size
    if max(w, h) > max_size:
        rgba.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
        w, h = rgba.size
    pad = max(4, round(max(w, h) * pad_ratio))
    canvas = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    canvas.paste(rgba, (pad, pad), rgba)
    return canvas


def remove_background_to_png(
    image_bytes: bytes,
    *,
    max_size: int = 768,
    model_name: str = "u2net_cloth_seg",
    remover: Callable[[bytes, str], bytes] | None = None,
) -> bytes:
    """Tách nền ảnh sản phẩm, cắt viền thừa và nén thành PNG trong suốt tối ưu cho 2D Canvas."""
    fn = remover or _default_rembg_remove
    raw_cutout = fn(image_bytes, model_name)
    with Image.open(io.BytesIO(raw_cutout)) as img:
        cleaned = trim_and_pad_rgba(img, max_size=max_size)
    out = io.BytesIO()
    cleaned.save(out, format="PNG", optimize=True)
    return out.getvalue()


class LocalDiskUploader:
    """Lưu PNG tách nền ra thư mục cục bộ (dùng để test hoặc preview khi chưa bật Cloudflare R2)."""

    def __init__(self, output_dir: Path, public_base_url: str = "/assets"):
        self._root = Path(output_dir)
        self._base = public_base_url.rstrip("/")

    def upload_png(self, key: str, png_bytes: bytes) -> str:
        clean = key.lstrip("/")
        target = self._root / clean
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(png_bytes)
        return f"{self._base}/{clean}"


class CloudflareR2Uploader:
    """Đẩy PNG tách nền lên Cloudflare R2 với Cache-Control bất biến ($0 phí egress)."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        public_base_url: str,
    ):
        import boto3  # type: ignore[import-not-found]
        from botocore.config import Config  # type: ignore[import-not-found]

        self._bucket = bucket
        self._public_base_url = public_base_url.rstrip("/")
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url.rstrip("/"),
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name="auto",
            config=Config(signature_version="s3v4"),
        )

    def upload_png(self, key: str, png_bytes: bytes) -> str:
        clean = key.lstrip("/")
        self._client.put_object(
            Bucket=self._bucket,
            Key=clean,
            Body=png_bytes,
            ContentType="image/png",
            CacheControl=IMMUTABLE_CACHE_CONTROL,
        )
        return f"{self._public_base_url}/{clean}"
