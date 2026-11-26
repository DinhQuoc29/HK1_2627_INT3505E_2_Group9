"""Unit tests cho ml/vton-worker (CatVTON contract, multi-pass upper+lower, WebP, R2 & webhook callback)."""
from __future__ import annotations

import io
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from catvton_engine import StubCatVTONEngine, _order_garments  # noqa: E402
from mannequin_store import MannequinStore, generate_placeholder_mannequins  # noqa: E402
from r2_uploader import LocalResultUploader  # noqa: E402
from worker_core import build_local_fastapi_app  # noqa: E402


def _make_garment_bytes(color: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (256, 320), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_garment_ordering_prioritizes_overall_and_chains_upper_lower():
    b1, b2, b3 = b"upper", b"lower", b"overall"
    assert [ct for ct, _ in _order_garments([("lower", b2), ("upper", b1)])] == ["upper", "lower"]
    assert [ct for ct, _ in _order_garments([("upper", b1), ("overall", b3), ("lower", b2)])] == ["overall"]


def test_worker_http_contract_webp_upload_auth_and_callback(tmp_path: Path):
    mannequins_dir = tmp_path / "mannequins"
    created = generate_placeholder_mannequins(mannequins_dir, size=(192, 256))
    assert len(created) == 16  # 4 người mẫu x (1 ảnh gốc + 3 mask upper/lower/overall)

    store = MannequinStore(mannequins_dir)
    engine = StubCatVTONEngine(store)
    uploader = LocalResultUploader(tmp_path / "r2", public_base_url="https://assets.example.com")

    fetched_urls: list[str] = []
    callbacks: list[dict] = []

    def _fetcher(url: str) -> bytes:
        fetched_urls.append(url)
        return _make_garment_bytes((220, 40, 80) if "shirt" in url else (30, 60, 140))

    def _cb(callback_url: str, *, webhook_secret: str, payload: dict):
        callbacks.append({"url": callback_url, "secret": webhook_secret, "payload": payload})

    app = build_local_fastapi_app(
        engine=engine,
        uploader=uploader,
        worker_token="worker-secret-123",
        webhook_secret="cb-secret-456",
        fetcher=_fetcher,
        callback_sender=_cb,
    )
    client = TestClient(app)

    payload = {
        "job_id": "0190a1b2-0000-7000-8000-000000000001",
        "bundle_hash": "a" * 64,
        "mannequin_id": "male_formal_01",
        "garment_items": [
            {
                "product_id": "0190a1b2-0000-7000-8000-000000000010",
                "slot": "men_shirts",
                "cloth_type": "upper",
                "image_url": "https://tiki.example/shirt-raw.jpg",
                "cutout_url": "https://assets.example.com/cutouts/shirt.png",
            },
            {
                "product_id": "0190a1b2-0000-7000-8000-000000000020",
                "slot": "men_trousers",
                "cloth_type": "lower",
                "image_url": "https://tiki.example/pants-raw.jpg",
                "cutout_url": None,
            },
        ],
        "output_r2_key": f"tryon/{'a' * 64}.webp",
        "callback_url": "https://api.example.com/api/v1/tryon/internal/callback",
    }

    # Thiếu Bearer token -> 401
    r_unauth = client.post("/render", json=payload)
    assert r_unauth.status_code == 401

    # Đúng Bearer token -> 200 completed, ưu tiên cutout_url cho áo, lưu WebP thật lên R2 và bắn callback!
    r_ok = client.post("/render", json=payload, headers={"Authorization": "Bearer worker-secret-123"})
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["status"] == "completed"
    assert body["result_url"] == f"https://assets.example.com/tryon/{'a' * 64}.webp"
    assert fetched_urls == [
        "https://assets.example.com/cutouts/shirt.png",
        "https://tiki.example/pants-raw.jpg",
    ]
    out_file = tmp_path / "r2" / "tryon" / f"{'a' * 64}.webp"
    assert out_file.exists()
    with Image.open(out_file) as webp:
        assert webp.format == "WEBP"

    assert len(callbacks) == 1
    assert callbacks[0]["secret"] == "cb-secret-456"
    assert callbacks[0]["payload"]["status"] == "completed"
