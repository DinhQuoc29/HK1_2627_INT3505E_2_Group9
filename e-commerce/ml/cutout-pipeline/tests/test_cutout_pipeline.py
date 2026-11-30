"""Unit tests cho ml/cutout-pipeline (tách nền 1 lần, trim+pad PNG, resume idempotent, cô lập lỗi)."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from batch_rembg import load_catalog_tasks, run_catalog_batch  # noqa: E402
from cutout_core import (  # noqa: E402
    LocalDiskUploader,
    compute_source_hash,
    compute_top_anchor_x,
    remove_background_to_png,
)


def _make_sample_png_with_margin() -> bytes:
    """Ảnh 200x200 trong suốt có hình chữ nhật 40x60 ở giữa để kiểm tra trim + pad."""
    img = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    for x in range(80, 120):
        for y in range(70, 130):
            img.putpixel((x, y), (200, 40, 60, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_remove_background_trims_and_preserves_alpha():
    sample = _make_sample_png_with_margin()
    out_bytes = remove_background_to_png(sample, max_size=768, remover=lambda b, m: b)
    with Image.open(io.BytesIO(out_bytes)) as result:
        assert result.format == "PNG"
        assert result.mode == "RGBA"
        # Sau khi trim 40x60 + pad 4px mỗi phía => 48x68 (nhỏ hơn nhiều so với 200x200 gốc).
        assert result.size == (48, 68)
        alpha = result.getchannel("A")
        assert alpha.getpixel((0, 0)) == 0
        assert alpha.getpixel((24, 34)) == 255


def test_compute_top_anchor_x_detects_asymmetric_shoulder():
    """Váy xòe lệch trái có phần vai nằm bên phải -> topAnchorX phải > 55% thay vì 50%."""
    img = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    # Cổ/vai tập trung ở x=[60..80] (tâm ~70%), còn tà váy xòe xuống góc trái x=[10..80].
    for y in range(0, 24):
        for x in range(60, 80):
            img.putpixel((x, y), (30, 30, 30, 255))
    for y in range(24, 100):
        for x in range(10, 80):
            img.putpixel((x, y), (30, 30, 30, 255))
    anchor_x = compute_top_anchor_x(img)
    assert 68.0 <= anchor_x <= 71.0


def test_catalog_batch_resume_and_error_isolation(tmp_path: Path):
    catalog = [
        {"id": "p1", "slot": "women_dresses", "image_url": "https://img/p1.jpg"},
        {"id": "p2", "slot": "women_bags", "image_url": "https://img/p2-broken.jpg"},
        {"id": "p3", "slot": "men_shoes", "image_url": "https://img/p3.jpg"},
    ]
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    manifest_path = tmp_path / "manifest.jsonl"
    uploader = LocalDiskUploader(tmp_path / "assets", public_base_url="https://cdn.local")
    sample = _make_sample_png_with_margin()

    def _fetcher(url: str) -> bytes:
        if "broken" in url:
            raise RuntimeError("404 Not Found")
        return sample

    # Lọc đúng 2 slot women_dresses & women_bags: p1 ready, p2 failed (không làm chết batch), p3 bị lọc ra.
    tasks1 = load_catalog_tasks(catalog_path, manifest_path=manifest_path, slots={"women_dresses", "women_bags"})
    assert [t.product_id for t in tasks1] == ["p1", "p2"]
    summary1 = run_catalog_batch(
        tasks1, uploader=uploader, manifest_path=manifest_path, fetcher=_fetcher, remover=lambda b, m: b
    )
    assert summary1 == {"ready": 1, "skipped": 0, "failed": 1}
    assert (tmp_path / "assets" / "cutouts" / "p1.png").exists()

    # Chạy lại (resume) với cùng ảnh gốc -> p1 phải bị skip ngay (idempotent, 0 lần xử lý thừa).
    tasks2 = load_catalog_tasks(catalog_path, manifest_path=manifest_path, slots={"women_dresses"})
    assert tasks2[0].existing_source_hash == compute_source_hash(sample)
    summary2 = run_catalog_batch(
        tasks2, uploader=uploader, manifest_path=manifest_path, fetcher=_fetcher, remover=lambda b, m: b
    )
    assert summary2 == {"ready": 0, "skipped": 1, "failed": 0}
