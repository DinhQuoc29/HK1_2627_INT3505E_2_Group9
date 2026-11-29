"""Gợi ý trang chủ + sản phẩm tương tự (SPEC-08), bộ lọc chung (SPEC-09), tôn trọng tắt cá nhân hóa (SPEC-10).

Phần service chạy trong transaction rồi rollback (dùng World của test_popular). Phần API dùng dữ liệu đã commit
trong danh mục riêng và dọn khi xong module.
"""
import time
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import create_app
from db import engine
from discovery.activity import service as activity
from discovery.recommendations import service
from test_popular import NOW, World

LIMIT = 10


@pytest.fixture
def world():
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            yield World(conn)
        finally:
            tx.rollback()


def _view(world, user, product, days_ago=0, kind="product_view"):
    world.c.execute(text("""INSERT INTO behavior_events (client_event_id, event_type, user_id, session_id, product_id,
                                                         quantity, order_id, unit_price, is_repeat, occurred_at)
                            VALUES (:id, :k, :u, :u, :p, :q, :o, :up, :r, :t)"""),
                    {"id": uuid.uuid4(), "k": kind, "u": user, "p": product,
                     "q": 1 if kind in ("add_to_cart", "purchase") else None,
                     "o": uuid.uuid4() if kind == "purchase" else None,
                     "up": 100_000 if kind == "purchase" else None,
                     "r": False if kind == "purchase" else None,
                     "t": NOW - timedelta(days=days_ago)})


def _ids(result):
    return [r.product_id for r in result.items]


def _two_category_world(world):
    """Hai danh mục: A (sở thích của buyer) và B (phổ biến hơn hẳn)."""
    slugs = list(world.categories)
    a, b = slugs[0], slugs[1]
    shop_a, shop_b = world.shop(), world.shop()
    liked = [world.product(shop_a, slug=a) for _ in range(3)]
    other = [world.product(shop_b, slug=b) for _ in range(3)]
    for p in other:
        world.events(p, "product_view", viewers=30)
    world.refresh()
    return liked, other


# ---------------------------------------------------------------------------------------------------
# Trang chủ
# ---------------------------------------------------------------------------------------------------
def test_guest_and_new_account_fall_back_to_popular(world):
    _two_category_world(world)
    s = Session(bind=world.c)
    guest = service.home(s, None, LIMIT, None, 1000)
    assert (guest.source, guest.fallback_reason) == ("popular", "guest") and guest.items
    fresh = service.home(s, world.user("buyer"), LIMIT, None, 1000)
    assert (fresh.source, fresh.fallback_reason) == ("popular", "cold_start")
    assert _ids(fresh) == _ids(guest)


def test_history_steers_home_suggestions_towards_preferred_category(world):
    liked, other = _two_category_world(world)
    buyer = world.user("buyer")
    _view(world, buyer, liked[0])
    _view(world, buyer, liked[1], kind="add_to_cart")
    s = Session(bind=world.c)
    result = service.home(s, buyer, LIMIT, None, 1000)
    assert (result.source, result.fallback_reason, result.model_version) == ("model", None, service.CONTENT_MODEL)
    top = _ids(result)[:3]
    assert set(top) == set(liked), "sản phẩm cùng danh mục yêu thích phải đứng đầu dù kém phổ biến"
    assert set(other) <= set(_ids(result)), "phần còn thiếu được bù bằng danh sách Phổ biến"


def test_purchased_items_are_not_suggested_again(world):
    liked, _ = _two_category_world(world)
    buyer = world.user("buyer")
    _view(world, buyer, liked[0], kind="purchase")
    result = service.home(Session(bind=world.c), buyer, LIMIT, None, 1000)
    assert liked[0] not in _ids(result) and liked[1] in _ids(result)


def test_opted_out_buyer_gets_popular_without_reading_history(world, monkeypatch):
    liked, _ = _two_category_world(world)
    buyer = world.user("buyer", personalization=False)
    _view(world, buyer, liked[0])
    monkeypatch.setattr(service, "build_profile", lambda *a: pytest.fail("không được đọc lịch sử"))
    monkeypatch.setattr(service, "precomputed_ranking", lambda *a: pytest.fail("không được dùng danh sách cá nhân"))
    result = service.home(Session(bind=world.c), buyer, LIMIT, None, 1000)
    assert (result.source, result.fallback_reason) == ("popular", "personalization_off")


def test_timeout_and_model_error_fall_back_to_eligible_popular(world, monkeypatch):
    liked, _ = _two_category_world(world)
    buyer = world.user("buyer")
    _view(world, buyer, liked[0])
    s = Session(bind=world.c)

    def slow(*args):
        time.sleep(0.05)
        return []

    monkeypatch.setattr(service, "content_ranking", slow)
    timed_out = service.home(s, buyer, LIMIT, None, 10)
    assert (timed_out.source, timed_out.fallback_reason) == ("popular", "timeout") and timed_out.items

    def broken(*args):
        raise RuntimeError("model hỏng")

    monkeypatch.setattr(service, "content_ranking", broken)
    failed = service.home(s, buyer, LIMIT, None, 1000)
    assert (failed.source, failed.fallback_reason) == ("popular", "model_error")
    assert _ids(failed) == _ids(timed_out)
    # Session vẫn dùng được sau lỗi (savepoint đã rollback).
    assert s.execute(text("SELECT 1")).scalar() == 1


def test_database_statement_timeout_is_enforced(world, monkeypatch):
    liked, _ = _two_category_world(world)
    buyer = world.user("buyer")
    _view(world, buyer, liked[0])
    s = Session(bind=world.c)
    monkeypatch.setattr(service, "build_profile", lambda s_, u: s_.execute(text("SELECT pg_sleep(0.2)")))
    result = service.home(s, buyer, LIMIT, None, 20)
    assert result.fallback_reason == "timeout"


def test_budget_cap_applies_on_model_and_fallback_paths(world):
    """SPEC-09: cap 100 -> giữ món giá 100, loại món 101, món hết hàng và món đã ngừng bán."""
    shop = world.shop()
    at_cap = world.product(shop, price=100)
    above = world.product(shop, price=101)
    no_stock = world.product(shop, price=50, stock=0)
    withdrawn = world.product(shop, price=50, status="inactive")
    world.refresh()
    s = Session(bind=world.c)
    buyer = world.user("buyer")
    for p in (at_cap, above, no_stock, withdrawn):
        _view(world, buyer, p)
    for user in (buyer, None):
        result = service.home(s, user, 50, 100, 1000)
        ids = _ids(result)
        assert at_cap in ids
        assert not {above, no_stock, withdrawn} & set(ids)
        assert all(r.price <= 100 for r in result.items)
    nothing = service.home(s, buyer, 10, 1, 1000)
    assert nothing.items == []


def test_precomputed_model_output_is_used_when_fresh(world):
    liked, other = _two_category_world(world)
    buyer = world.user("buyer")
    world.c.execute(text("""INSERT INTO user_recommendations (user_id, product_id, rank, score, model_version, generated_at)
                            VALUES (:u, :p, 1, 0.9, 'als-test', now())"""), {"u": buyer, "p": other[2]})
    result = service.home(Session(bind=world.c), buyer, LIMIT, None, 1000)
    assert (result.source, result.model_version) == ("model", "als-test")
    assert _ids(result)[0] == other[2]


# ---------------------------------------------------------------------------------------------------
# Sản phẩm tương tự
# ---------------------------------------------------------------------------------------------------
def test_similar_products_share_attributes_and_exclude_the_viewed_item(world):
    slugs = list(world.categories)
    shop = world.shop()
    base = world.product(shop, slug=slugs[0], price=200_000)
    world.c.execute(text("UPDATE products SET brand = 'Sony', name_normalized = 'tai nghe sony wh' WHERE id = :p"),
                    {"p": base})
    twin = world.product(shop, slug=slugs[0], price=210_000)
    world.c.execute(text("UPDATE products SET brand = 'Sony', name_normalized = 'tai nghe sony xb' WHERE id = :p"),
                    {"p": twin})
    cousin = world.product(shop, slug=slugs[1], price=5_000_000)
    world.events(cousin, "product_view", viewers=50)
    world.refresh()
    s = Session(bind=world.c)
    result = service.similar(s, base, 10, None)
    ids = _ids(result)
    assert base not in ids and ids[0] == twin and result.model_version == service.SIMILAR_MODEL
    capped = service.similar(s, base, 10, 1_000_000)
    assert cousin not in _ids(capped)


def test_similar_for_unknown_product_is_404(world):
    from common.errors import ProblemError
    with pytest.raises(ProblemError) as err:
        service.similar(Session(bind=world.c), uuid.uuid4(), 5, None)
    assert err.value.status == 404


# ---------------------------------------------------------------------------------------------------
# Sự kiện purchase phía server
# ---------------------------------------------------------------------------------------------------
def test_purchase_events_respect_opt_out(world):
    from orders.model import Order, OrderItem
    shop = world.shop()
    p = world.product(shop)
    s = Session(bind=world.c)
    for enabled, expected in ((True, 1), (False, 0)):
        buyer = world.user("buyer", personalization=enabled)
        order = Order(id=uuid.uuid4(), buyer_id=buyer, shop_id=shop)
        order.items = [OrderItem(product_id=p, quantity=2, unit_price=100_000)]
        assert activity.record_purchases(s, buyer, [order]) == expected
        stored = world.c.execute(text("SELECT count(*) FROM behavior_events WHERE user_id = :u AND event_type = 'purchase'"),
                                 {"u": buyer}).scalar()
        assert stored == expected


# ---------------------------------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def _register(client, personalization=True):
    email = f"{uuid.uuid4().hex[:10]}@rectest.local"
    r = client.post("/api/v1/users", json={"email": email, "password": "Matkhau123", "full_name": "Nguoi Mua"})
    assert r.status_code == 201
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.put("/api/v1/users/me/privacy-settings", headers=h,
                      json={"personalization_enabled": personalization}).status_code == 200
    return r.json()["user"]["id"], h


@pytest.fixture(scope="module", autouse=True)
def _cleanup():
    yield
    with engine.begin() as c:
        c.execute(text("""DELETE FROM recommendation_requests WHERE user_id IN
                          (SELECT id FROM users WHERE email LIKE '%@rectest.local')"""))
        c.execute(text("DELETE FROM behavior_events WHERE user_id IN (SELECT id FROM users WHERE email LIKE '%@rectest.local')"))
        c.execute(text("DELETE FROM users WHERE email LIKE '%@rectest.local'"))


def test_home_endpoint_reports_source_and_validates_input(client):
    r = client.get("/api/v1/recommendations/home", params={"limit": 5})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["placement"] == "home" and body["source"] == "popular" and body["fallback_reason"] == "guest"
    for bad in ({"limit": 0}, {"limit": 51}, {"max_price": 0}):
        assert client.get("/api/v1/recommendations/home", params=bad).status_code == 422
    assert client.get("/api/v1/recommendations/home", headers={"Authorization": "Bearer rac"}).status_code == 401
    _, h = _register(client, personalization=False)
    assert client.get("/api/v1/recommendations/home", headers=h).json()["fallback_reason"] == "personalization_off"


def test_similar_endpoint_404_for_unknown_product(client):
    r = client.get(f"/api/v1/products/{uuid.uuid4()}/similar")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/problem+json")


def test_events_are_stored_for_guests_and_dropped_after_opt_out(client):
    session = str(uuid.uuid4())
    product = uuid.uuid4()
    event = {"client_event_id": str(uuid.uuid4()), "event_type": "product_view", "product_id": str(product),
             "placement": "home", "dwell_ms": 1200}
    r = client.post("/api/v1/events", json={"events": [event]}, headers={"X-Session-Id": session})
    assert r.status_code == 202 and r.json() == {"received": 1, "stored": 1, "personalization_enabled": None}
    again = client.post("/api/v1/events", json={"events": [event]}, headers={"X-Session-Id": session})
    assert again.json()["stored"] == 0, "gửi lại cùng client_event_id không tạo bản trùng"

    user_id, h = _register(client, personalization=False)
    off = dict(event, client_event_id=str(uuid.uuid4()))
    r = client.post("/api/v1/events", json={"events": [off]}, headers={**h, "X-Session-Id": session})
    assert r.status_code == 202 and r.json()["stored"] == 0 and r.json()["personalization_enabled"] is False
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM behavior_events WHERE user_id = :u"), {"u": user_id}).scalar() == 0
        c.execute(text("DELETE FROM behavior_events WHERE product_id = :p"), {"p": product})
        c.commit()


@pytest.mark.parametrize("bad, headers", [
    ({"events": [{"client_event_id": str(uuid.uuid4()), "event_type": "product_view"}]}, True),   # thiếu product_id
    ({"events": [{"client_event_id": str(uuid.uuid4()), "event_type": "search"}]}, True),          # thiếu query
    ({"events": [{"client_event_id": str(uuid.uuid4()), "event_type": "purchase",
                  "product_id": str(uuid.uuid4())}]}, True),                                       # chỉ server ghi
    ({"events": []}, True),
    ({"events": [{"client_event_id": str(uuid.uuid4()), "event_type": "search", "search_query": "a"}]}, False),
])
def test_invalid_event_batches_are_rejected(client, bad, headers):
    h = {"X-Session-Id": str(uuid.uuid4())} if headers else {}
    assert client.post("/api/v1/events", json=bad, headers=h).status_code == 422


def test_session_header_must_be_uuid(client):
    body = {"events": [{"client_event_id": str(uuid.uuid4()), "event_type": "search", "search_query": "ao"}]}
    r = client.post("/api/v1/events", json=body, headers={"X-Session-Id": "khong-phai-uuid"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "X-Session-Id"
