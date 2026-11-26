"""Upload ảnh kết quả Try-On (.webp) thẳng lên Cloudflare R2 ($0 egress)."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"


class ResultUploader(Protocol):
    def upload_webp(self, key: str, webp_bytes: bytes) -> str: ...


class CloudflareR2ResultUploader:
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

    def upload_webp(self, key: str, webp_bytes: bytes) -> str:
        clean = key.lstrip("/")
        self._client.put_object(
            Bucket=self._bucket,
            Key=clean,
            Body=webp_bytes,
            ContentType="image/webp",
            CacheControl=IMMUTABLE_CACHE_CONTROL,
        )
        return f"{self._public_base_url}/{clean}"


class LocalResultUploader:
    """Lưu kết quả ra đĩa cục bộ để dev/test khi chưa cấu hình R2."""

    def __init__(self, output_dir: Path, public_base_url: str = "https://cdn.example.local"):
        self._root = Path(output_dir)
        self._base = public_base_url.rstrip("/")

    def upload_webp(self, key: str, webp_bytes: bytes) -> str:
        clean = key.lstrip("/")
        target = self._root / clean
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(webp_bytes)
        return f"{self._base}/{clean}"
