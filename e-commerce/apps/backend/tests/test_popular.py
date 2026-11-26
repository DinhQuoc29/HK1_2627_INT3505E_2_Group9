"""Popular (SPEC-08/09/10): công thức điểm, bộ lọc lúc đọc, giới hạn theo shop, người mới, API.

Phần công thức và service chạy trong một transaction rồi rollback, nên không để lại dữ liệu.
Phần API cần dữ liệu đã commit: tạo trong danh mục riêng của test và xóa khi xong module.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import create_app
from db import engine
from discovery.popular import scoring, service

NOW = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
if NOW > datetime.now(timezone.utc):
    NOW -= timedelta(days=1)                # mọi mốc thời gian của test đều ở quá khứ
DOM = "@populartest.local"


# ---------------------------------------------------------------------------------------------------
# Dựng dữ liệu
# ---------------------------------------------------------------------------------------------------
class World:
    def __init__(self, conn):
        self.c = conn
        tag = uuid.uuid4().hex[:8]
        self.parent_slug = self.c.execute(text("SELECT slug FROM categories WHERE level = 1 ORDER BY slug LIMIT 1")).scalar()
        parent_id = self.c.execute(text("SELECT id FROM categories WHERE slug = :s"), {"s": self.parent_slug}).scalar()
        self.province = self.c.execute(text("SELECT code FROM provinces ORDER BY code LIMIT 1")).scalar()
        self.categories = {}
        for i in range(3):
            slug = f"test-pop-{tag}-{i}"
            cid = uuid.uuid4()
            self.c.execute(text("""INSERT INTO categories (id, parent_id, name, slug, level)
                                   VALUES (:id, :p, :n, :s, 2)"""), {"id": cid, "p": parent_id, "n": slug, "s": slug})
            self.categories[slug] = cid
        self.slug = f"test-pop-{tag}-0"
        self.buyer = self.user("buyer")

    def user(self, role="seller", personalization=True):
        uid = uuid.uuid4()
        self.c.execute(text("""INSERT INTO users (id, email, full_name, role, email_verified_at)
                               VALUES (:id, :e, 'Test', :r, now())"""),
                       {"id": uid, "e": f"{uid.hex[:12]}{DOM}", "r": role})
        self.c.execute(text("INSERT INTO privacy_settings (user_id, personalization_enabled) VALUES (:u, :p)"),
                       {"u": uid, "p": personalization})
        return uid

    def shop(self):
        sid = uuid.uuid4()
        self.c.execute(text("INSERT INTO shops (id, owner_user_id, name, province_code) VALUES (:id, :o, 'Shop test', :p)"),
                       {"id": sid, "o": self.user(), "p": self.province})
        return sid

    def product(self, shop, *, slug=None, price=100_000, stock=10, status="active", rating=(0, 0), age_days=60):
        pid = uuid.uuid4()
        self.c.execute(text("""
            INSERT INTO products (id, shop_id, category_id, name, name_normalized, price, status,
                                  rating_avg, rating_count, created_at, updated_at)
            VALUES (:id, :shop, :cat, :name, :name, :price, :status, :ra, :rc, :t, :t)"""),
            {"id": pid, "shop": shop, "cat": self.categories[slug or self.slug], "name": f"sp {pid.hex[:6]}",
             "price": price, "status": status, "ra": rating[0], "rc": rating[1],
             "t": NOW - timedelta(days=age_days)})
        self.c.execute(text("INSERT INTO inventories (product_id, quantity) VALUES (:p, :q)"), {"p": pid, "q": stock})
        return pid

    def events(self, product, kind, *, days_ago=0, viewers=1, repeat=1, user=False):
        rows = []
        for v in range(viewers):
            who = uuid.uuid4()
            for r in range(repeat):
                rows.append({"id": uuid.uuid4(), "k": kind, "u": self.buyer if user or kind == "add_to_cart" else None,
                             "s": who, "p": product, "q": 1 if kind == "add_to_cart" else None,
                             "t": NOW - timedelta(days=days_ago, seconds=r)})
        if kind == "add_to_cart" and viewers > 1:      # mỗi người thêm giỏ là một user khác nhau
            for row in rows:
                row["u"] = row["s"]
        self.c.execute(text("""INSERT INTO behavior_events (client_event_id, event_type, user_id, session_id, product_id,
                                                            quantity, occurred_at)
                               VALUES (:id, :k, :u, :s, :p, :q, :t)"""), rows)

    def order(self, product, *, status="completed", days_ago=0):
        shop = self.c.execute(text("SELECT shop_id FROM products WHERE id = :p"), {"p": product}).scalar()
        oid, checkout, t = uuid.uuid4(), uuid.uuid4(), NOW - timedelta(days=days_ago)
        self.c.execute(text("""INSERT INTO checkouts (id, buyer_id, idempotency_key, request_hash, total_amount)
                               VALUES (:id, :b, :k, :h, 100000)"""),
                       {"id": checkout, "b": self.buyer, "k": checkout.hex, "h": "0" * 64})
        self.c.execute(text("""
            INSERT INTO orders (id, checkout_id, buyer_id, shop_id, status, total_amount, shipping_name, shipping_phone,
                                shipping_address, paid_at, shipped_at, completed_at, cancelled_at, cancelled_by)
            VALUES (:id, :c, :b, :s, :st, 100000, 'A', '0900000000', 'HN', :t,
                    CASE WHEN :st IN ('shipping', 'completed') THEN CAST(:t AS timestamptz) END,
                    CASE WHEN :st = 'completed' THEN CAST(:t AS timestamptz) END,
                    CASE WHEN :st = 'cancelled' THEN CAST(:t AS timestamptz) END,
                    CASE WHEN :st = 'cancelled' THEN 'buyer' END)"""),
            {"id": oid, "c": checkout, "b": self.buyer, "s": shop, "st": status, "t": t})
        self.c.execute(text("""INSERT INTO order_items (id, order_id, product_id, product_name, unit_price, quantity, line_total)
                               VALUES (:id, :o, :p, 'sp', 100000, 1, 100000)"""),
                       {"id": uuid.uuid4(), "o": oid, "p": product})

    def refresh(self):
        return scoring.refresh(self.c, NOW)

    def popularity(self, product):
        return self.c.execute(text("SELECT * FROM product_popularity WHERE product_id = :p"), {"p": product}).mappings().first()

    def score(self, product):
        row = self.popularity(product)
        return row["score"] if row else 0.0


@pytest.fixture
def world():
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            yield World(conn)
        finally:
            tx.rollback()


# ---------------------------------------------------------------------------------------------------
# Công thức điểm
# ---------------------------------------------------------------------------------------------------
def test_recent_interest_beats_older_bigger_interest(world):
    shop = world.shop()
    trending, faded = world.product(shop), world.product(shop)
    world.events(trending, "product_view", days_ago=0, viewers=10)
    world.events(trending, "product_view", days_ago=1, viewers=10)
    world.events(faded, "product_view", days_ago=25, viewers=30)
    world.refresh()
    assert world.popularity(faded)["unique_viewers_30d"] > world.popularity(trending)["unique_viewers_30d"]
    assert world.score(trending) > 5 * world.score(faded)


def test_repeated_views_and_clicks_from_one_session_count_once(world):
    shop = world.shop()
    bot, real = world.product(shop), world.product(shop)
    world.events(bot, "product_view", viewers=1, repeat=300)
    world.events(bot, "click", viewers=1, repeat=300)
    world.events(real, "product_view", viewers=5)
    world.refresh()
    stats = world.popularity(bot)
    assert stats["views_30d"] == 300 and stats["clicks_30d"] == 300 and stats["unique_viewers_30d"] == 1
    assert world.score(real) > world.score(bot)


def test_only_paid_orders_count_and_cancellations_are_removed(world):
    shop = world.shop()
    cancelled, paid = world.product(shop), world.product(shop)
    for _ in range(3):
        world.order(cancelled, status="cancelled")
    world.order(paid, status="shipping", days_ago=2)
    world.refresh()
    assert world.popularity(cancelled) is None
    assert world.popularity(paid)["orders_30d"] == 1 and world.popularity(paid)["units_sold_30d"] == 1
    # Đơn bị hủy sau khi job đã tính: lần chạy sau phải trừ ra.
    world.c.execute(text("""UPDATE orders SET status = 'cancelled', shipped_at = NULL, cancelled_at = now(),
                                              cancelled_by = 'seller'
                             WHERE id IN (SELECT order_id FROM order_items WHERE product_id = :p)"""), {"p": paid})
    world.refresh()
    assert world.popularity(paid) is None


def test_activity_older_than_window_is_ignored(world):
    shop = world.shop()
    old = world.product(shop, age_days=90)
    world.events(old, "product_view", days_ago=40, viewers=50)
    world.order(old, days_ago=40)
    world.refresh()
    assert world.popularity(old) is None


def test_good_ratings_lift_score_and_few_ratings_are_pulled_to_the_mean(world):
    shop = world.shop()
    loved, hated = world.product(shop, rating=(5, 40)), world.product(shop, rating=(1, 40))
    one_review = world.product(shop, rating=(5, 1))
    for p in (loved, hated, one_review):
        world.events(p, "product_view", viewers=10)
    world.refresh()
    assert world.score(loved) > world.score(one_review) > world.score(hated)


def test_weights_follow_the_formula(world):
    shop = world.shop()
    p = world.product(shop)
    world.events(p, "product_view", viewers=2)          # 2 x 1
    world.events(p, "click", viewers=2)                 # 2 x 0.5
    world.events(p, "add_to_cart", viewers=1)           # 1 x 3
    world.order(p)                                      # 1 x 10
    world.refresh()
    m = world.c.execute(text("SELECT COALESCE(sum(rating_avg*rating_count)/NULLIF(sum(rating_count),0), 3) FROM products")).scalar()
    multiplier = 1 + 0.1 * (float(m) - 3)               # chưa có đánh giá nào: R = m
    assert world.score(p) == pytest.approx((2 + 1 + 3 + 10) * multiplier, rel=1e-6)


# ---------------------------------------------------------------------------------------------------
# Bộ lọc lúc đọc, giới hạn shop, người mới
# ---------------------------------------------------------------------------------------------------
def _ids(rows):
    return [r.product_id for r in rows]


def test_hot_but_unsellable_items_are_filtered_and_unscored_items_still_appear(world):
    shop = world.shop()
    hidden = world.product(shop, status="inactive")
    sold_out = world.product(shop, stock=0)
    pricey = world.product(shop, price=5_000_000)
    ok = world.product(shop)
    newcomer = world.product(shop, age_days=1)          # chưa ai xem
    for p in (hidden, sold_out, pricey):
        world.events(p, "product_view", viewers=50)
    world.events(ok, "product_view", viewers=3)
    world.refresh()
    s = Session(bind=world.c)
    got = _ids(service.ranked(s, 10, max_price=1_000_000, category=world.slug))
    assert got == [ok, newcomer]
    assert pricey in _ids(service.ranked(s, 10, category=world.slug))


def test_one_shop_cannot_fill_the_list(world):
    big, small = world.shop(), world.shop()
    big_items = [world.product(big) for _ in range(6)]
    small_items = [world.product(small) for _ in range(2)]
    for i, p in enumerate(big_items):
        world.events(p, "product_view", viewers=40 - i)
    for i, p in enumerate(small_items):
        world.events(p, "product_view", viewers=10 - i)
    world.refresh()
    s = Session(bind=world.c)
    top4 = _ids(service.ranked(s, 4, category=world.slug))     # cap = 2 sản phẩm mỗi shop
    assert top4 == big_items[:2] + small_items
    top8 = _ids(service.ranked(s, 8, category=world.slug))     # thiếu hàng: phần vượt cap thêm vào cuối
    assert top8 == top4 + big_items[2:]


def test_parent_category_and_exclude(world):
    shop = world.shop()
    a = world.product(shop)
    b = world.product(shop, slug=list(world.categories)[1])
    s = Session(bind=world.c)
    everything = 100_000                                       # DB dev có thể đã có catalog seed
    under_parent = _ids(service.ranked(s, everything, category=world.parent_slug))
    assert a in under_parent and b in under_parent
    assert a not in _ids(service.ranked(s, everything, category=world.parent_slug, exclude=[a]))


def test_new_user_mix_rotates_categories_and_is_stable_per_seed(world):
    for slug in world.categories:
        for _ in range(8):
            world.events(world.product(world.shop(), slug=slug), "product_view", viewers=100)
    world.refresh()
    s = Session(bind=world.c)
    first = service.new_user_mix(s, 20, seed="u1:2026-11-27")
    assert first == service.new_user_mix(s, 20, seed="u1:2026-11-27")
    k = min(service.NEW_USER_CATEGORIES, len({r.category_id for r in service.ranked(s, 500, shop_cap=20)}))
    assert len({r.category_id for r in first[:k]}) == k       # vòng đầu: mỗi danh mục một món
    assert len(first) == 20 and len(set(_ids(first))) == 20


def test_popular_works_before_the_job_has_ever_run(world):
    world.c.execute(text("DELETE FROM product_popularity"))
    shop = world.shop()
    older, newer = world.product(shop, age_days=30), world.product(shop, age_days=2)
    rated = world.product(shop, age_days=60, rating=(4, 3))
    s = Session(bind=world.c)
    assert _ids(service.ranked(s, 10, category=world.slug)) == [rated, newer, older]


# ---------------------------------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def api():
    client = TestClient(create_app(rate_limit_per_minute=0, email_backend="memory"))
    with engine.begin() as conn:
        w = World(conn)
        shop = w.shop()
        items = [w.product(shop, price=100_000 + i) for i in range(3)]
        for i, p in enumerate(items):
            w.events(p, "product_view", viewers=30 - 10 * i)
        w.refresh()
    yield client, w, items
    with engine.begin() as conn:
        conn.execute(text(f"""DELETE FROM recommendation_requests
                              WHERE id IN (SELECT request_id FROM recommendation_items
                                            WHERE product_id = ANY(:p))"""), {"p": items})
        conn.execute(text("DELETE FROM behavior_events WHERE product_id = ANY(:p)"), {"p": items})
        conn.execute(text("DELETE FROM product_popularity WHERE product_id = ANY(:p)"), {"p": items})
        conn.execute(text("DELETE FROM product_daily_stats WHERE product_id = ANY(:p)"), {"p": items})
        conn.execute(text("DELETE FROM order_items WHERE product_id = ANY(:p)"), {"p": items})
        conn.execute(text(f"DELETE FROM orders WHERE buyer_id IN (SELECT id FROM users WHERE email LIKE '%{DOM}')"))
        conn.execute(text(f"DELETE FROM checkouts WHERE buyer_id IN (SELECT id FROM users WHERE email LIKE '%{DOM}')"))
        conn.execute(text("DELETE FROM products WHERE id = ANY(:p)"), {"p": items})
        conn.execute(text(f"DELETE FROM shops WHERE owner_user_id IN (SELECT id FROM users WHERE email LIKE '%{DOM}')"))
        conn.execute(text("DELETE FROM categories WHERE slug LIKE 'test-pop-%'"))
        conn.execute(text(f"DELETE FROM users WHERE email LIKE '%{DOM}'"))


def _login(client, personalization: bool):
    email = f"{uuid.uuid4().hex[:10]}{DOM}"
    r = client.post("/api/v1/users", json={"email": email, "password": "Matkhau123", "full_name": "Nguoi Mua"})
    assert r.status_code == 201
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.put("/api/v1/users/me/privacy-settings", headers=headers,
                      json={"personalization_enabled": personalization}).status_code == 200
    return r.json()["user"]["id"], headers


def _logged(request_id):
    with engine.connect() as c:
        req = c.execute(text("SELECT * FROM recommendation_requests WHERE id = :i"), {"i": request_id}).mappings().one()
        items = c.execute(text("SELECT product_id, price_at_time FROM recommendation_items WHERE request_id = :i ORDER BY rank"),
                          {"i": request_id}).all()
    return req, items


def test_guest_gets_ranked_cards_and_the_request_is_logged(api):
    client, w, items = api
    session_id = str(uuid.uuid4())
    r = client.get("/api/v1/recommendations/popular", params={"category": w.slug, "limit": 2},
                   headers={"X-Session-Id": session_id})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["placement"] == "popular" and body["computed_at"] is not None
    assert [i["id"] for i in body["items"]] == [str(p) for p in items[:2]]
    assert body["items"][0]["score"] > body["items"][1]["score"] > 0
    assert {"name", "price", "in_stock", "shop", "image_url"} <= set(body["items"][0])
    req, logged = _logged(body["request_id"])
    assert req["user_id"] is None and str(req["session_id"]) == session_id and req["source"] == "popular"
    assert (req["requested_count"], req["returned_count"]) == (2, 2)
    assert [(str(p), price) for p, price in logged] == [(i["id"], i["price"]) for i in body["items"]]


def test_opted_out_buyer_gets_the_same_list_and_is_not_linked_in_the_log(api):
    client, w, items = api
    params = {"category": w.slug}
    guest = client.get("/api/v1/recommendations/popular", params=params).json()
    off_id, off = _login(client, personalization=False)
    on_id, on = _login(client, personalization=True)
    r_off = client.get("/api/v1/recommendations/popular", params=params, headers=off).json()
    r_on = client.get("/api/v1/recommendations/popular", params=params, headers=on).json()
    assert [i["id"] for i in r_off["items"]] == [i["id"] for i in guest["items"]] == [i["id"] for i in r_on["items"]]
    assert _logged(r_off["request_id"])[0]["user_id"] is None
    assert str(_logged(r_on["request_id"])[0]["user_id"]) == on_id


def test_budget_and_validation(api):
    client, w, items = api
    r = client.get("/api/v1/recommendations/popular", params={"category": w.slug, "max_price": 100_001})
    assert [i["id"] for i in r.json()["items"]] == [str(p) for p in items[:2]]
    assert _logged(r.json()["request_id"])[0]["max_price"] == 100_001
    for bad in ({"max_price": 0}, {"limit": 0}, {"limit": 51}):
        assert client.get("/api/v1/recommendations/popular", params=bad).status_code == 422
    assert client.get("/api/v1/recommendations/popular", headers={"Authorization": "Bearer x"}).status_code == 401
    assert client.get("/api/v1/recommendations/popular", headers={"X-Session-Id": "rac"}).status_code == 200


def test_new_user_endpoint_is_stable_for_the_same_session(api):
    client, _, _ = api
    h = {"X-Session-Id": str(uuid.uuid4())}
    a = client.get("/api/v1/recommendations/new-user", params={"limit": 10}, headers=h)
    b = client.get("/api/v1/recommendations/new-user", params={"limit": 10}, headers=h)
    assert a.status_code == b.status_code == 200 and a.json()["placement"] == "new_user"
    assert [i["id"] for i in a.json()["items"]] == [i["id"] for i in b.json()["items"]]
    assert a.json()["request_id"] != b.json()["request_id"]
