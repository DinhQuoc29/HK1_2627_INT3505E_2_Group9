"""Unit test độc lập cho module Try-On (không cần kết nối Postgres khi chạy cục bộ).

Kiểm tra toàn bộ luồng tiết kiệm chi phí:
- Hash chuẩn hóa bất biến theo thứ tự món và bỏ qua phụ kiện (túi/giày)
- Cache HIT trên R2 trả 200 ngay lập tức, không gọi GPU và KHÔNG trừ quota user
- Quota theo user chặn 429 + Retry-After khi hết lượt GPU trong ngày
- Lỗi/timeout từ GPU worker chuyển sang failed + fallback_to_2d=True và KHÔNG làm mất quota user
- Async callback nội bộ (có xác thực X-Tryon-Webhook-Secret) cập nhật job & ghi cache R2 idempotent
- Quyền sở hữu job (403 khi xem job người khác) & kiểm tra file migration + OpenAPI
"""
from __future__ import annotations

import pathlib
import sys
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

SRC_DIR = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from common.errors import ProblemError  # noqa: E402
from common.r2_storage import InMemoryR2Storage, cutout_key, tryon_key  # noqa: E402
from config import Settings  # noqa: E402
from tryon import service  # noqa: E402
from tryon.hasher import catvton_cloth_type, compute_bundle_hash, split_items  # noqa: E402
from tryon.model import CutoutStatus, TryOnJobStatus  # noqa: E402
from tryon.schema import CreateTryOnJobRequest, WorkerCallbackRequest  # noqa: E402
from tryon.vton_client import DisabledVtonWorkerClient, VtonDispatchResult  # noqa: E402

MIGRATION_006 = pathlib.Path(__file__).resolve().parent.parent / "migrations" / "006_outfit_tryon_and_cutouts.sql"
OPENAPI_YAML = pathlib.Path(__file__).resolve().parent.parent / "openapi.yaml"


class _FakeSession:
    def refresh(self, obj, **kwargs):
        return obj

    def flush(self):
        return None


@dataclass
class _FakeStore:
    users: dict[uuid.UUID, SimpleNamespace] = field(default_factory=dict)
    products: dict[uuid.UUID, SimpleNamespace] = field(default_factory=dict)
    primary_images: dict[uuid.UUID, str] = field(default_factory=dict)
    cutouts: dict[uuid.UUID, SimpleNamespace] = field(default_factory=dict)
    cache: dict[str, SimpleNamespace] = field(default_factory=dict)
    jobs: dict[uuid.UUID, SimpleNamespace] = field(default_factory=dict)


class _StubWorker:
    def __init__(self, result: VtonDispatchResult):
        self.result = result
        self.calls: list[dict] = []

    def submit(self, **kwargs) -> VtonDispatchResult:
        self.calls.append(kwargs)
        return self.result


def _patch_store(monkeypatch, store: _FakeStore):
    from accounts import repository as accounts_repo
    from tryon import repository as tryon_repo

    monkeypatch.setattr(accounts_repo, "get_user", lambda s, uid: store.users.get(uid))
    monkeypatch.setattr(tryon_repo, "get_cache", lambda s, h: store.cache.get(h))

    def _bump(s, entry):
        entry.hit_count += 1
        entry.last_hit_at = datetime.now(timezone.utc)
        return entry

    def _upsert_cache(s, *, bundle_hash, mannequin_id, garment_items, result_r2_key, result_url):
        existing = store.cache.get(bundle_hash)
        if existing is not None:
            existing.result_r2_key = result_r2_key
            existing.result_url = result_url
            existing.hit_count += 1
            return existing
        entry = SimpleNamespace(
            bundle_hash=bundle_hash,
            mannequin_id=mannequin_id,
            garment_items=garment_items,
            result_r2_key=result_r2_key,
            result_url=result_url,
            hit_count=1,
            created_at=datetime.now(timezone.utc),
            last_hit_at=datetime.now(timezone.utc),
        )
        store.cache[bundle_hash] = entry
        return entry

    def _add_job(s, job):
        now = datetime.now(timezone.utc)
        if getattr(job, "created_at", None) is None:
            job.created_at = now
        if getattr(job, "updated_at", None) is None:
            job.updated_at = now
        store.jobs[job.id] = job
        return job

    def _count_gpu_jobs(s, user_id, since):
        return sum(
            1
            for j in store.jobs.values()
            if j.user_id == user_id
            and j.created_at >= since
            and not j.cache_hit
            and j.status != TryOnJobStatus.FAILED.value
        )

    def _load_products(s, pids):
        return (
            {pid: store.products[pid] for pid in pids if pid in store.products},
            {pid: store.primary_images[pid] for pid in pids if pid in store.primary_images},
            {pid: store.cutouts[pid] for pid in pids if pid in store.cutouts},
        )

    monkeypatch.setattr(tryon_repo, "bump_cache_hit", _bump)
    monkeypatch.setattr(tryon_repo, "upsert_cache", _upsert_cache)
    monkeypatch.setattr(tryon_repo, "add_job", _add_job)
    monkeypatch.setattr(tryon_repo, "get_job", lambda s, jid: store.jobs.get(jid))
    monkeypatch.setattr(tryon_repo, "get_job_for_update", lambda s, jid: store.jobs.get(jid))
    monkeypatch.setattr(tryon_repo, "count_user_gpu_jobs_since", _count_gpu_jobs)
    monkeypatch.setattr(
        tryon_repo,
        "get_cutouts_by_product_ids",
        lambda s, pids: {pid: store.cutouts[pid] for pid in pids if pid in store.cutouts},
    )
    monkeypatch.setattr(tryon_repo, "load_products_with_images", _load_products)


def _seed_store():
    store = _FakeStore()
    u1, u2 = uuid.uuid4(), uuid.uuid4()
    store.users[u1] = SimpleNamespace(id=u1, role="buyer", email="u1@example.com")
    store.users[u2] = SimpleNamespace(id=u2, role="buyer", email="u2@example.com")

    dress_id, bag1_id, bag2_id, inactive_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    for pid, status in [
        (dress_id, "active"),
        (bag1_id, "active"),
        (bag2_id, "active"),
        (inactive_id, "inactive"),
    ]:
        store.products[pid] = SimpleNamespace(id=pid, status=status)
        store.primary_images[pid] = f"https://tiki.example/{pid}.jpg"

    store.cutouts[dress_id] = SimpleNamespace(
        product_id=dress_id,
        status=CutoutStatus.READY.value,
        cutout_url=f"https://cdn.example.local/{cutout_key(dress_id)}",
        updated_at=datetime.now(timezone.utc),
    )
    return store, u1, u2, dress_id, bag1_id, bag2_id, inactive_id


def _settings(**overrides) -> Settings:
    base = {
        "jwt_secret_key": "x" * 40,
        "tryon_daily_quota": 2,
        "tryon_webhook_secret": "super-secret-callback-key",
        "r2_public_base_url": "https://cdn.example.local",
    }
    base.update(overrides)
    return Settings(**base)


def test_hasher_ignores_accessories_and_item_order():
    shirt, pants, bag, shoes = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    w1, a1 = split_items([
        {"product_id": shirt, "slot": "men_shirts"},
        {"product_id": pants, "slot": "men_trousers"},
        {"product_id": bag, "slot": "men_bags"},
    ])
    w2, a2 = split_items([
        {"product_id": pants, "slot": "men_trousers"},
        {"product_id": shoes, "slot": "men_shoes"},
        {"product_id": shirt, "slot": "men_shirts"},
    ])
    assert len(w1) == 2 and len(a1) == 1
    assert len(w2) == 2 and len(a2) == 1
    assert catvton_cloth_type("women_dresses") == "overall"
    assert catvton_cloth_type("women_bags") is None
    assert compute_bundle_hash("male_formal_01", w1) == compute_bundle_hash("male_formal_01", w2)
    assert compute_bundle_hash("male_formal_01", w1) != compute_bundle_hash("male_casual_01", w1)


def test_only_accessories_rejected_with_422(monkeypatch):
    store, u1, _, _, bag1_id, _, _ = _seed_store()
    _patch_store(monkeypatch, store)
    req = CreateTryOnJobRequest(mannequin_id="female_party_01", items=[{"product_id": bag1_id, "slot": "women_bags"}])
    with pytest.raises(ProblemError) as exc:
        service.create_tryon_job(_FakeSession(), user_id=u1, req=req, settings=_settings(), vton_client=DisabledVtonWorkerClient())
    assert exc.value.status == 422
    assert exc.value.slug == "no-wearable-garments"


def test_cache_hit_skips_gpu_and_preserves_quota_even_when_bag_changes(monkeypatch):
    store, u1, u2, dress_id, bag1_id, bag2_id, _ = _seed_store()
    _patch_store(monkeypatch, store)
    st = _settings(tryon_daily_quota=2)
    worker = _StubWorker(
        VtonDispatchResult(
            status="completed",
            result_r2_key="tryon/mock.webp",
            result_url="https://cdn.example.local/tryon/mock.webp",
        )
    )

    # Lần 1 (u1): Cache MISS -> gọi GPU 1 lần, trừ 1 quota (remaining 2 -> 1).
    req1 = CreateTryOnJobRequest(
        mannequin_id="female_party_01",
        items=[{"product_id": dress_id, "slot": "women_dresses"}, {"product_id": bag1_id, "slot": "women_bags"}],
    )
    out1 = service.create_tryon_job(_FakeSession(), user_id=u1, req=req1, settings=st, vton_client=worker)
    assert out1.status == "completed"
    assert out1.cache_hit is False
    assert out1.quota.used_today == 1 and out1.quota.remaining == 1
    assert len(worker.calls) == 1
    assert out1.wearable_items[0].cutout_url == f"https://cdn.example.local/{cutout_key(dress_id)}"

    # Lần 2 (u2 đổi túi khác nhưng cùng váy + cùng người mẫu): Cache HIT -> $0, không gọi GPU, quota u2 vẫn nguyên 2!
    req2 = CreateTryOnJobRequest(
        mannequin_id="female_party_01",
        items=[{"product_id": dress_id, "slot": "women_dresses"}, {"product_id": bag2_id, "slot": "women_bags"}],
    )
    out2 = service.create_tryon_job(_FakeSession(), user_id=u2, req=req2, settings=st, vton_client=worker)
    assert out2.status == "completed"
    assert out2.cache_hit is True
    assert out2.result_url == out1.result_url
    assert out2.quota.used_today == 0 and out2.quota.remaining == 2
    assert len(worker.calls) == 1  # Không gọi thêm GPU nào!
    assert store.cache[out1.bundle_hash].hit_count == 2


def test_quota_limit_enforced_and_failed_worker_does_not_burn_quota(monkeypatch):
    store, u1, _, dress_id, _, _, _ = _seed_store()
    _patch_store(monkeypatch, store)
    st = _settings(tryon_daily_quota=1)

    # Worker lỗi/tắt -> trả failed + fallback_to_2d=True và KHÔNG trừ quota của user!
    req_fail = CreateTryOnJobRequest(mannequin_id="female_party_01", items=[{"product_id": dress_id, "slot": "women_dresses"}])
    out_fail = service.create_tryon_job(
        _FakeSession(), user_id=u1, req=req_fail, settings=st, vton_client=DisabledVtonWorkerClient()
    )
    assert out_fail.status == "failed"
    assert out_fail.fallback_to_2d is True
    assert out_fail.error_code == "worker_unavailable"
    assert out_fail.quota.used_today == 0 and out_fail.quota.remaining == 1

    # Worker chạy async -> chiếm 1 quota (remaining = 0).
    async_worker = _StubWorker(VtonDispatchResult(status="running"))
    out_async = service.create_tryon_job(_FakeSession(), user_id=u1, req=req_fail, settings=st, vton_client=async_worker)
    assert out_async.status == "running"
    assert out_async.quota.used_today == 1 and out_async.quota.remaining == 0

    # Gửi tiếp tổ hợp mới khi hết quota -> 429 + Retry-After.
    req_next = CreateTryOnJobRequest(mannequin_id="female_office_01", items=[{"product_id": dress_id, "slot": "women_dresses"}])
    with pytest.raises(ProblemError) as exc:
        service.create_tryon_job(_FakeSession(), user_id=u1, req=req_next, settings=st, vton_client=async_worker)
    assert exc.value.status == 429
    assert exc.value.slug == "tryon-quota-exceeded"
    assert int(exc.value.headers["Retry-After"]) >= 1


def test_async_callback_populates_cache_and_owner_isolation(monkeypatch):
    store, u1, u2, dress_id, _, _, _ = _seed_store()
    _patch_store(monkeypatch, store)
    st = _settings(tryon_daily_quota=3)
    storage = InMemoryR2Storage()
    async_worker = _StubWorker(VtonDispatchResult(status="running"))

    req = CreateTryOnJobRequest(mannequin_id="female_party_01", items=[{"product_id": dress_id, "slot": "women_dresses"}])
    out = service.create_tryon_job(_FakeSession(), user_id=u1, req=req, settings=st, vton_client=async_worker)
    assert out.status == "running"

    # Người khác xem job của u1 -> 403 Forbidden.
    with pytest.raises(ProblemError) as exc:
        service.get_job_for_user(_FakeSession(), user_id=u2, job_id=out.id, settings=st)
    assert exc.value.status == 403

    # Callback hoàn tất từ Modal -> cập nhật job + ghi cache R2 (idempotent).
    r2_key = tryon_key(out.bundle_hash)
    cb = WorkerCallbackRequest(job_id=out.id, status="completed", result_r2_key=r2_key)
    updated = service.handle_worker_callback(_FakeSession(), payload=cb, storage=storage)
    assert updated.status == "completed"
    assert updated.result_url == storage.public_url(r2_key)
    assert out.bundle_hash in store.cache

    # Gọi lại callback lần 2 phải idempotent (không tăng hit_count).
    service.handle_worker_callback(_FakeSession(), payload=cb, storage=storage)
    assert store.cache[out.bundle_hash].hit_count == 1


def test_routes_http_contract_and_webhook_auth(monkeypatch):
    from accounts.authentication import CurrentAuth, current_auth
    from fastapi import FastAPI
    from common.errors import register_error_handlers
    from tryon import routes as tryon_routes

    store, u1, _, dress_id, _, _, _ = _seed_store()
    _patch_store(monkeypatch, store)
    st = _settings(tryon_daily_quota=3)

    @contextmanager
    def _fake_scope():
        yield _FakeSession()

    monkeypatch.setattr(tryon_routes, "session_scope", _fake_scope)

    app = FastAPI()
    app.state.settings = st
    app.state.r2_storage = InMemoryR2Storage()
    app.state.vton_client = _StubWorker(VtonDispatchResult(status="running"))
    register_error_handlers(app)
    app.include_router(tryon_routes.router)
    app.dependency_overrides[current_auth] = lambda: CurrentAuth(
        user=store.users[u1], session=SimpleNamespace(id=uuid.uuid4())
    )

    client = TestClient(app)

    r_man = client.get("/api/v1/tryon/mannequins")
    assert r_man.status_code == 200 and len(r_man.json()["items"]) == 4

    r_cut = client.get(f"/api/v1/tryon/cutouts?product_ids={dress_id}")
    assert r_cut.status_code == 200
    assert r_cut.json()["items"][0]["status"] == "ready"

    r_job = client.post(
        "/api/v1/tryon/jobs",
        json={"mannequin_id": "female_party_01", "items": [{"product_id": str(dress_id), "slot": "women_dresses"}]},
    )
    assert r_job.status_code == 202
    job_id = r_job.json()["id"]

    # Callback thiếu secret -> 401 problem+json
    r_cb_bad = client.post("/api/v1/tryon/internal/callback", json={"job_id": job_id, "status": "completed"})
    assert r_cb_bad.status_code == 401
    assert r_cb_bad.headers["content-type"].startswith("application/problem+json")

    # Callback đúng secret -> 200 + poll lại job ra completed!
    r_cb_ok = client.post(
        "/api/v1/tryon/internal/callback",
        headers={"X-Tryon-Webhook-Secret": st.tryon_webhook_secret},
        json={"job_id": job_id, "status": "completed"},
    )
    assert r_cb_ok.status_code == 200
    r_poll = client.get(f"/api/v1/tryon/jobs/{job_id}")
    assert r_poll.status_code == 200 and r_poll.json()["status"] == "completed"


def test_migration_006_and_openapi_valid():
    sql = MIGRATION_006.read_text(encoding="utf-8")
    for table_name in ("product_cutout_assets", "tryon_bundle_cache", "tryon_jobs"):
        assert f"CREATE TABLE IF NOT EXISTS {table_name}" in sql

    spec = yaml.safe_load(OPENAPI_YAML.read_text(encoding="utf-8"))
    for path in (
        "/api/v1/tryon/mannequins",
        "/api/v1/tryon/cutouts",
        "/api/v1/tryon/quota",
        "/api/v1/tryon/jobs",
        "/api/v1/tryon/jobs/{job_id}",
        "/api/v1/tryon/internal/callback",
    ):
        assert path in spec["paths"]
