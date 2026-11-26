"""Client lưu trữ ảnh tĩnh trên Cloudflare R2 (chuẩn S3 API, $0 phí egress).

Chia 3 prefix cố định trong cùng 1 bucket:
- mannequins/{mannequin_id}.png        : ảnh người mẫu chuẩn + mask
- cutouts/{product_id}.png             : ảnh PNG tách nền 1 lần cho sản phẩm
- tryon/{bundle_hash}.webp             : ảnh kết quả CatVTON cache toàn cục
"""
from __future__ import annotations

import logging
import uuid
from typing import Protocol

from config import Settings

log = logging.getLogger("tryon")

IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"


class ObjectStorage(Protocol):
    @property
    def is_configured(self) -> bool: ...

    def public_url(self, key: str) -> str: ...

    def upload_bytes(self, key: str, data: bytes, *, content_type: str, cache_control: str = IMMUTABLE_CACHE_CONTROL) -> str: ...


def cutout_key(product_id: uuid.UUID | str) -> str:
    return f"cutouts/{product_id}.png"


def tryon_key(bundle_hash: str) -> str:
    return f"tryon/{bundle_hash}.webp"


def mannequin_key(mannequin_id: str, variant: str = "preview") -> str:
    ext = "png" if variant != "preview" else "webp"
    suffix = "" if variant == "preview" else f"_{variant}"
    return f"mannequins/{mannequin_id}{suffix}.{ext}"


class CloudflareR2Storage:
    """Adapter Cloudflare R2 dùng boto3 (nạp lười để backend vẫn chạy khi dev chưa cài boto3)."""

    def __init__(self, settings: Settings):
        self._endpoint_url = settings.r2_endpoint_url.rstrip("/")
        self._bucket = settings.r2_bucket
        self._access_key_id = settings.r2_access_key_id
        self._secret_access_key = settings.r2_secret_access_key
        self._public_base_url = settings.r2_public_base_url.rstrip("/")
        self._client = None

    @property
    def is_configured(self) -> bool:
        return bool(
            self._endpoint_url
            and self._bucket
            and self._access_key_id
            and self._secret_access_key
            and self._public_base_url
        )

    def public_url(self, key: str) -> str:
        clean = key.lstrip("/")
        if self._public_base_url:
            return f"{self._public_base_url}/{clean}"
        return f"/assets/{clean}"

    def _get_client(self):
        if self._client is None:
            if not self.is_configured:
                raise RuntimeError("Cloudflare R2 chưa được cấu hình đầy đủ (R2_ENDPOINT_URL, R2_BUCKET, ...).")
            try:
                import boto3  # type: ignore[import-not-found]
                from botocore.config import Config  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("Cần cài đặt `boto3` để upload ảnh lên Cloudflare R2.") from exc
            self._client = boto3.client(
                "s3",
                endpoint_url=self._endpoint_url,
                aws_access_key_id=self._access_key_id,
                aws_secret_access_key=self._secret_access_key,
                region_name="auto",
                config=Config(signature_version="s3v4"),
            )
        return self._client

    def upload_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        cache_control: str = IMMUTABLE_CACHE_CONTROL,
    ) -> str:
        clean = key.lstrip("/")
        self._get_client().put_object(
            Bucket=self._bucket,
            Key=clean,
            Body=data,
            ContentType=content_type,
            CacheControl=cache_control,
        )
        url = self.public_url(clean)
        log.info("r2_uploaded key=%s bytes=%d", clean, len(data))
        return url


class InMemoryR2Storage:
    """Storage giả lập trong bộ nhớ dùng cho unit test và môi trường local không kết nối R2."""

    def __init__(self, public_base_url: str = "https://cdn.example.local"):
        self._public_base_url = public_base_url.rstrip("/")
        self.objects: dict[str, tuple[bytes, str]] = {}

    @property
    def is_configured(self) -> bool:
        return True

    def public_url(self, key: str) -> str:
        return f"{self._public_base_url}/{key.lstrip('/')}"

    def upload_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        cache_control: str = IMMUTABLE_CACHE_CONTROL,
    ) -> str:
        clean = key.lstrip("/")
        self.objects[clean] = (data, content_type)
        return self.public_url(clean)


def build_r2_storage(settings: Settings) -> CloudflareR2Storage:
    return CloudflareR2Storage(settings)
