"""CLI tách nền PNG 1 lần cho toàn bộ catalog (từ JSON Tiki hoặc trực tiếp từ PostgreSQL).

Đặc điểm:
- Idempotent: so sánh `source_image_hash`; ảnh gốc không đổi thì bỏ qua ngay, không tách lại.
- Resumable: ghi checkpoint JSONL (`cutout-manifest.jsonl`) cho chế độ catalog JSON hoặc upsert trực tiếp vào `product_cutout_assets` cho chế độ PostgreSQL.
- Cô lập lỗi: 1 ảnh hỏng URL không làm dừng cả batch.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import httpx

from cutout_core import (
    CloudflareR2Uploader,
    CutoutUploader,
    LocalDiskUploader,
    compute_source_hash,
    cutout_r2_key,
    remove_background_to_png,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("cutout.batch")


@dataclass(frozen=True)
class ProductImageTask:
    product_id: str
    image_url: str
    existing_source_hash: str | None = None


@dataclass(frozen=True)
class ProcessResult:
    product_id: str
    status: str  # "ready" | "skipped" | "failed"
    source_image_hash: str = ""
    cutout_r2_key: str = ""
    cutout_url: str = ""
    error_code: str | None = None


def download_image(url: str, *, timeout: float = 15.0) -> bytes:
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return resp.content


def process_one(
    task: ProductImageTask,
    *,
    uploader: CutoutUploader,
    model_name: str = "u2net_cloth_seg",
    max_size: int = 768,
    fetcher: Callable[[str], bytes] = download_image,
    remover: Callable[[bytes, str], bytes] | None = None,
) -> ProcessResult:
    key = cutout_r2_key(task.product_id)
    try:
        raw_bytes = fetcher(task.image_url)
    except Exception as exc:
        log.warning("download_failed product_id=%s err=%s", task.product_id, exc)
        return ProcessResult(
            product_id=task.product_id,
            status="failed",
            cutout_r2_key=key,
            error_code="download_failed",
        )

    src_hash = compute_source_hash(raw_bytes)
    if task.existing_source_hash and task.existing_source_hash == src_hash:
        return ProcessResult(
            product_id=task.product_id,
            status="skipped",
            source_image_hash=src_hash,
            cutout_r2_key=key,
        )

    try:
        png_bytes = remove_background_to_png(raw_bytes, max_size=max_size, model_name=model_name, remover=remover)
        url = uploader.upload_png(key, png_bytes)
    except Exception as exc:
        log.warning("cutout_failed product_id=%s err=%s", task.product_id, exc)
        return ProcessResult(
            product_id=task.product_id,
            status="failed",
            source_image_hash=src_hash,
            cutout_r2_key=key,
            error_code="cutout_or_upload_failed",
        )

    return ProcessResult(
        product_id=task.product_id,
        status="ready",
        source_image_hash=src_hash,
        cutout_r2_key=key,
        cutout_url=url,
    )


def load_catalog_tasks(
    catalog_json: Path,
    *,
    manifest_path: Path | None = None,
    slots: set[str] | None = None,
    limit: int | None = None,
) -> list[ProductImageTask]:
    existing: dict[str, str] = {}
    if manifest_path and manifest_path.exists():
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("status") == "ready" and row.get("source_image_hash"):
                existing[str(row["product_id"])] = str(row["source_image_hash"])

    raw = json.loads(catalog_json.read_text(encoding="utf-8"))
    items = raw["products"] if isinstance(raw, dict) and "products" in raw else raw
    tasks: list[ProductImageTask] = []
    for prod in items:
        if slots:
            group = str(prod.get("slot") or prod.get("group") or prod.get("category_group") or "").lower()
            if group not in slots:
                continue
        pid = str(prod.get("id") or prod.get("product_id") or "").strip()
        img = str(prod.get("image_url") or prod.get("thumbnail_url") or "").strip()
        if not pid or not img:
            continue
        tasks.append(ProductImageTask(product_id=pid, image_url=img, existing_source_hash=existing.get(pid)))
        if limit and len(tasks) >= limit:
            break
    return tasks


def run_catalog_batch(
    tasks: Iterable[ProductImageTask],
    *,
    uploader: CutoutUploader,
    manifest_path: Path,
    model_name: str = "u2net_cloth_seg",
    max_size: int = 768,
    fetcher: Callable[[str], bytes] = download_image,
    remover: Callable[[bytes, str], bytes] | None = None,
) -> dict[str, int]:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    counts = {"ready": 0, "skipped": 0, "failed": 0}
    with manifest_path.open("a", encoding="utf-8") as mf:
        for task in tasks:
            res = process_one(
                task,
                uploader=uploader,
                model_name=model_name,
                max_size=max_size,
                fetcher=fetcher,
                remover=remover,
            )
            counts[res.status] += 1
            if res.status != "skipped":
                mf.write(
                    json.dumps(
                        {
                            "product_id": res.product_id,
                            "status": res.status,
                            "source_image_hash": res.source_image_hash,
                            "cutout_r2_key": res.cutout_r2_key,
                            "cutout_url": res.cutout_url,
                            "error_code": res.error_code,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
    return counts


def run_db_sync(
    database_url: str,
    *,
    uploader: CutoutUploader,
    model_name: str = "u2net_cloth_seg",
    max_size: int = 768,
    limit: int = 500,
) -> dict[str, int]:
    """Quét bảng products/product_images trên PostgreSQL, tách nền các SP chưa ready và upsert `product_cutout_assets`."""
    import psycopg

    counts = {"ready": 0, "skipped": 0, "failed": 0}
    query = """
        SELECT p.id::text AS product_id,
               pi.url AS image_url,
               pca.source_image_hash
        FROM products p
        JOIN LATERAL (
            SELECT url FROM product_images
            WHERE product_id = p.id
            ORDER BY position ASC
            LIMIT 1
        ) pi ON TRUE
        LEFT JOIN product_cutout_assets pca ON pca.product_id = p.id
        WHERE p.status = 'active'
          AND (pca.product_id IS NULL OR pca.status <> 'ready')
        ORDER BY p.created_at DESC
        LIMIT %s
    """
    upsert_sql = """
        INSERT INTO product_cutout_assets
            (product_id, source_image_hash, cutout_r2_key, cutout_url, status, error_code, updated_at)
        VALUES (%s::uuid, %s, %s, %s, %s, %s, now())
        ON CONFLICT (product_id) DO UPDATE SET
            source_image_hash = EXCLUDED.source_image_hash,
            cutout_r2_key = EXCLUDED.cutout_r2_key,
            cutout_url = EXCLUDED.cutout_url,
            status = EXCLUDED.status,
            error_code = EXCLUDED.error_code,
            updated_at = now()
    """
    conn_str = database_url.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(conn_str) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (limit,))
            rows = cur.fetchall()
            for pid, image_url, existing_hash in rows:
                res = process_one(
                    ProductImageTask(product_id=pid, image_url=image_url, existing_source_hash=existing_hash),
                    uploader=uploader,
                    model_name=model_name,
                    max_size=max_size,
                )
                counts[res.status] += 1
                if res.status in ("ready", "failed"):
                    cur.execute(
                        upsert_sql,
                        (
                            res.product_id,
                            res.source_image_hash or ("0" * 64),
                            res.cutout_r2_key,
                            res.cutout_url or "",
                            res.status,
                            res.error_code,
                        ),
                    )
            conn.commit()
    return counts


def _build_uploader(args: argparse.Namespace) -> CutoutUploader:
    if args.local_out:
        return LocalDiskUploader(Path(args.local_out), public_base_url=args.public_base_url)
    return CloudflareR2Uploader(
        endpoint_url=os.environ["R2_ENDPOINT_URL"],
        bucket=os.environ["R2_BUCKET"],
        access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        public_base_url=os.environ["R2_PUBLIC_BASE_URL"],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch tách nền PNG 1 lần cho sản phẩm thời trang.")
    parser.add_argument("--source", choices=("catalog", "db"), required=True)
    parser.add_argument("--catalog-json", type=Path, help="Đường dẫn snapshot catalog JSON Tiki")
    parser.add_argument("--manifest", type=Path, default=Path("out/cutout-manifest.jsonl"))
    parser.add_argument("--slots", default="", help="Lọc theo slot, phân cách dấu phẩy")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--local-out", default="", help="Xuất ra đĩa cục bộ thay vì R2 để test")
    parser.add_argument("--public-base-url", default="/assets")
    parser.add_argument("--model", default="u2net_cloth_seg", help="Model rembg: u2net_cloth_seg | birefnet-general")
    parser.add_argument("--max-size", type=int, default=768)
    parser.add_argument("--limit", type=int, default=200)
    args = parser.parse_args()

    uploader = _build_uploader(args)
    if args.source == "catalog":
        if not args.catalog_json:
            raise SystemExit("Cần truyền --catalog-json khi dùng --source catalog")
        slot_set = {s.strip().lower() for s in args.slots.split(",") if s.strip()} or None
        tasks = load_catalog_tasks(args.catalog_json, manifest_path=args.manifest, slots=slot_set, limit=args.limit)
        summary = run_catalog_batch(tasks, uploader=uploader, manifest_path=args.manifest, model_name=args.model, max_size=args.max_size)
    else:
        if not args.database_url:
            raise SystemExit("Cần đặt DATABASE_URL hoặc truyền --database-url khi dùng --source db")
        summary = run_db_sync(args.database_url, uploader=uploader, model_name=args.model, max_size=args.max_size, limit=args.limit)

    log.info("cutout_batch_done summary=%s", summary)


if __name__ == "__main__":
    main()
