"""Đánh giá sau mua (SPEC-19..21): quyền gửi, một lần mỗi dòng hàng, sửa/gỡ, admin ẩn, điểm trung bình."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import create_app
from db import engine

DOM = "@reviewtest.local"


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def _account(client, role="buyer"):
    email = f"{uuid.uuid4().hex[:10]}{DOM}"
    r = client.post("/api/v1/users", json={"email": email, "password": "Matkhau123", "full_name": f"Người {role}"})
    uid = r.json()["user"]["id"]
    if role != "buyer":
        with engine.begin() as c:
            c.execute(text("UPDATE users SET role = :r WHERE id = :u"), {"r": role, "u": uid})
    return uid, {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def shop_product(client):
    seller, _ = _account(client, "seller")
    shop, product = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as c:
        cat = c.execute(text("SELECT id FROM categories WHERE level = 2 ORDER BY slug LIMIT 1")).scalar()
        c.execute(text("INSERT INTO shops (id, owner_user_id, name, province_code) VALUES (:s, :u, 'Shop review', '01')"),
                  {"s": shop, "u": seller})
        c.execute(text("""INSERT INTO products (id, shop_id, category_id, name, name_normalized, price)
                          VALUES (:p, :s, :c, 'Ấm đun', 'am dun', 100000)"""), {"p": product, "s": shop, "c": cat})
        c.execute(text("INSERT INTO inventories (product_id, quantity) VALUES (:p, 10)"), {"p": product})
    yield shop, product
    with engine.begin() as c:
        c.execute(text("DELETE FROM reviews WHERE product_id = :p"), {"p": product})
        c.execute(text("DELETE FROM order_items WHERE product_id = :p"), {"p": product})
        c.execute(text("DELETE FROM orders WHERE shop_id = :s"), {"s": shop})
        c.execute(text(f"DELETE FROM checkouts WHERE buyer_id IN (SELECT id FROM users WHERE email LIKE '%{DOM}')"))
        c.execute(text("DELETE FROM inventories WHERE product_id = :p"), {"p": product})
        c.execute(text("DELETE FROM products WHERE id = :p"), {"p": product})
        c.execute(text("DELETE FROM shops WHERE id = :s"), {"s": shop})
        c.execute(text(f"DELETE FROM users WHERE email LIKE '%{DOM}'"))


def _bought(buyer, shop, product, status="completed"):
    """Tạo một đơn của buyer (đã commit) và trả id dòng hàng."""
    checkout, order, item = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("""INSERT INTO checkouts (id, buyer_id, idempotency_key, request_hash, total_amount)
                          VALUES (:id, :b, :k, :h, 100000)"""), {"id": checkout, "b": buyer, "k": checkout.hex, "h": "0" * 64})
        c.execute(text("""
            INSERT INTO orders (id, checkout_id, buyer_id, shop_id, status, total_amount, shipping_name, shipping_phone,
                                shipping_address, paid_at, shipped_at, completed_at)
            VALUES (:id, :c, :b, :s, :st, 100000, 'A', '0900000000', 'HN', now(),
                    CASE WHEN :st IN ('shipping','completed') THEN now() END,
                    CASE WHEN :st = 'completed' THEN now() END)"""),
                  {"id": order, "c": checkout, "b": buyer, "s": shop, "st": status})
        c.execute(text("""INSERT INTO order_items (id, order_id, product_id, product_name, unit_price, quantity, line_total)
                          VALUES (:id, :o, :p, 'Ấm đun', 100000, 1, 100000)"""), {"id": item, "o": order, "p": product})
    return item


def _rating(product):
    with engine.connect() as c:
        avg, count = c.execute(text("SELECT rating_avg, rating_count FROM products WHERE id = :p"), {"p": product}).one()
    return float(avg), count


def test_purchaser_reviews_once_and_rating_is_recomputed(client, shop_product):
    shop, product = shop_product
    buyer, h = _account(client)
    item = _bought(buyer, shop, product)
    r = client.post(f"/api/v1/order-items/{item}/review", headers=h, json={"rating": 4, "content": " Tốt "})
    assert r.status_code == 201 and r.json()["content"] == "Tốt" and r.json()["author"] == {"full_name": "Người buyer"}
    assert "user_id" not in r.json() and "email" not in str(r.json())
    assert _rating(product) == (4.0, 1)
    again = client.post(f"/api/v1/order-items/{item}/review", headers=h, json={"rating": 5})
    assert again.status_code == 409 and again.json()["type"] == "/problems/already-reviewed"
    order = client.get("/api/v1/orders", headers=h).json()["items"][0]
    assert order["items"][0]["has_review"] is True

    public = client.get(f"/api/v1/products/{product}/reviews").json()
    assert [x["id"] for x in public["items"]] == [r.json()["id"]]


def test_only_completed_orders_of_the_buyer_can_be_reviewed(client, shop_product):
    shop, product = shop_product
    owner, owner_h = _account(client)
    stranger, stranger_h = _account(client)
    paid = _bought(owner, shop, product, status="paid")
    assert client.post(f"/api/v1/order-items/{paid}/review", headers=owner_h, json={"rating": 5}).status_code == 409
    done = _bought(owner, shop, product)
    assert client.post(f"/api/v1/order-items/{done}/review", headers=stranger_h, json={"rating": 1}).status_code == 403
    assert client.post(f"/api/v1/order-items/{uuid.uuid4()}/review", headers=owner_h, json={"rating": 5}).status_code == 404
    assert client.post(f"/api/v1/order-items/{done}/review", json={"rating": 5}).status_code == 401
    for bad in ({"rating": 0}, {"rating": 6}, {"rating": "5"}, {"rating": 3, "content": "x" * 2001}, {}):
        assert client.post(f"/api/v1/order-items/{done}/review", headers=owner_h, json=bad).status_code == 422


def test_concurrent_submissions_create_a_single_review(client, shop_product):
    shop, product = shop_product
    buyer, h = _account(client)
    item = _bought(buyer, shop, product)
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(pool.map(
            lambda _: client.post(f"/api/v1/order-items/{item}/review", headers=h, json={"rating": 5}).status_code,
            range(4)))
    assert codes == [201, 409, 409, 409]
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM reviews WHERE order_item_id = :i"), {"i": item}).scalar() == 1


def test_author_edits_and_removes_and_cannot_review_again(client, shop_product):
    shop, product = shop_product
    buyer, h = _account(client)
    _, other = _account(client)
    item = _bought(buyer, shop, product)
    review = client.post(f"/api/v1/order-items/{item}/review", headers=h, json={"rating": 2}).json()
    url = f"/api/v1/reviews/{review['id']}"
    assert client.patch(url, headers=other, json={"rating": 5}).status_code == 403
    edited = client.patch(url, headers=h, json={"rating": 5, "content": "Đã sửa"})
    assert edited.status_code == 200 and edited.json()["rating"] == 5
    assert client.patch(url, headers=h, json={}).status_code == 422
    mine = client.get("/api/v1/users/me/reviews", headers=h).json()["items"]
    assert [x["id"] for x in mine] == [review["id"]]

    before = _rating(product)
    assert client.delete(url, headers=other).status_code == 403
    assert client.delete(url, headers=h).status_code == 204
    after = _rating(product)
    assert after[1] == before[1] - 1, "review đã gỡ không còn tính vào điểm"
    assert review["id"] not in [x["id"] for x in client.get(f"/api/v1/products/{product}/reviews").json()["items"]]
    assert client.post(f"/api/v1/order-items/{item}/review", headers=h, json={"rating": 5}).status_code == 409
    assert client.patch(url, headers=h, json={"rating": 1}).status_code == 404


def test_admin_hides_and_restores_reviews(client, shop_product):
    shop, product = shop_product
    buyer, h = _account(client)
    _, admin = _account(client, "admin")
    item = _bought(buyer, shop, product)
    review = client.post(f"/api/v1/order-items/{item}/review", headers=h, json={"rating": 1}).json()
    url = f"/api/v1/reviews/{review['id']}/visibility"
    assert client.put(url, headers=h, json={"status": "hidden"}).status_code == 403
    count = _rating(product)[1]
    hidden = client.put(url, headers=admin, json={"status": "hidden"})
    assert hidden.status_code == 200 and hidden.json()["status"] == "hidden" and _rating(product)[1] == count - 1
    assert client.put(url, headers=admin, json={"status": "visible"}).json()["status"] == "visible"
    assert _rating(product)[1] == count
    assert client.put(url, headers=admin, json={"status": "deleted"}).status_code == 422
    assert client.put(f"/api/v1/reviews/{uuid.uuid4()}/visibility", headers=admin, json={"status": "hidden"}).status_code == 404


def test_public_review_list_pages_with_cursor(client, shop_product):
    shop, product = shop_product
    for _ in range(3):
        buyer, h = _account(client)
        item = _bought(buyer, shop, product)
        client.post(f"/api/v1/order-items/{item}/review", headers=h, json={"rating": 5})
    first = client.get(f"/api/v1/products/{product}/reviews", params={"limit": 2}).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = client.get(f"/api/v1/products/{product}/reviews", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert not {x["id"] for x in first["items"]} & {x["id"] for x in second["items"]}
    assert client.get(f"/api/v1/products/{product}/reviews", params={"cursor": "rac"}).status_code == 400
    assert client.get(f"/api/v1/products/{uuid.uuid4()}/reviews").status_code == 404
