"""Kiểm thử bảo mật theo OWASP API Security Top 10 2023 (B10, T15 security review).

API1 BOLA — truy cập chéo đơn/lượt mua/giỏ/sản phẩm giữa hai người mua và hai shop.
API2 Broken Authentication — token giả mạo, sai chữ ký, alg=none, phiên đã đăng xuất.
API3 BOPLA — mass assignment (tự gán role) và lộ trường nhạy cảm trong response.
API5 BFLA — gọi chức năng của vai trò khác.
Injection — chuỗi SQL trong tham số tìm kiếm không làm lỗi hay lộ dữ liệu.

Mọi thay đổi chạy trong một transaction và bị rollback khi xong (cùng cách test_checkout_api).
"""
import base64
import json

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

import db
from accounts.model import User
from app import create_app
from catalog.model import Category, Product, Shop
from orders.model import Inventory, Order

PASSWORD = "Matkhau123"


@pytest.fixture
def world(monkeypatch):
    with db.engine.connect() as connection:
        connection.begin()
        monkeypatch.setattr(db, "SessionLocal", sessionmaker(
            bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint",
        ))
        app = create_app(rate_limit_per_minute=0, email_backend="memory")
        clients = {}

        def login(email):
            c = TestClient(app)
            r = c.post("/api/v1/auth/sessions", json={"email": email, "password": PASSWORD})
            assert r.status_code == 201, r.text
            c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
            return c

        def signup(name, role="buyer"):
            c = TestClient(app)
            email = f"{db.new_id()}@sec.test"
            r = c.post("/api/v1/users", json={"email": email, "password": PASSWORD, "full_name": name})
            assert r.status_code == 201, r.text
            if role != "buyer":
                with db.session_scope() as s:
                    s.get(User, r.json()["user"]["id"]).role = role
                return login(email), r.json()["user"]["id"]
            c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
            return c, r.json()["user"]["id"]

        for key in ("buyer_a", "buyer_b"):
            clients[key], clients[key + "_id"] = signup(key)
        products = {}
        suffix = db.new_id()
        with db.session_scope() as s:
            parent = Category(name=f"Sec {suffix}", slug=f"sec-{suffix}", level=1)
            leaf = Category(name="Sec leaf", slug=f"sec-leaf-{suffix}", level=2, parent=parent)
            s.add(leaf)
            s.flush()
            leaf_id = leaf.id
        for key in ("seller_a", "seller_b"):
            clients[key], seller_id = signup(key, "seller")
            with db.session_scope() as s:
                product = Product(shop=Shop(owner_user_id=seller_id, name=f"Shop {key}", province_code="01"),
                                  category_id=leaf_id, name=f"Hàng {key}", name_normalized=f"hang {key}", price=50_000)
                s.add(product)
                s.flush()
                s.add(Inventory(product_id=product.id, quantity=10))
                products[key] = product.id
        clients["admin"], _ = signup("admin", "admin")

        a = clients["buyer_a"]
        assert a.post("/api/v1/cart/items", json={"product_id": str(products["seller_a"]), "quantity": 1}).status_code == 200
        r = a.post("/api/v1/checkouts", headers={"Idempotency-Key": "sec-1"}, json={
            "items": [{"product_id": str(products["seller_a"]), "quantity": 1, "expected_unit_price": 50_000}],
            "shipping": {"name": "Người A", "phone": "0912345678", "address": "1 Đường A"},
        })
        assert r.status_code == 201, r.text
        checkout = r.json()
        yield clients, products, checkout, login


# ---------------------------------------------------------------------------------------------------
# API1 — Broken Object Level Authorization
# ---------------------------------------------------------------------------------------------------
def test_buyer_cannot_read_or_cancel_another_buyers_purchase(world):
    clients, _, checkout, _ = world
    b = clients["buyer_b"]
    order_id = checkout["orders"][0]["id"]
    assert b.get(f"/api/v1/orders/{order_id}").status_code in (403, 404)
    assert b.get(f"/api/v1/checkouts/{checkout['id']}").status_code in (403, 404)
    assert b.get(f"/api/v1/checkouts/{checkout['id']}/payment").status_code in (403, 404)
    assert b.post(f"/api/v1/orders/{order_id}/cancellation").status_code in (403, 404)
    assert all(o["id"] != order_id for o in b.get("/api/v1/orders").json()["items"])
    with db.session_scope() as s:
        assert s.get(Order, order_id).status == "paid", "yêu cầu bị từ chối không đổi trạng thái"


def test_seller_only_sees_and_ships_orders_of_own_shop(world):
    clients, _, checkout, _ = world
    order_id = checkout["orders"][0]["id"]
    other = clients["seller_b"]
    assert other.get(f"/api/v1/orders/{order_id}").status_code in (403, 404)
    assert other.post(f"/api/v1/orders/{order_id}/shipment").status_code in (403, 404)
    assert all(o["id"] != order_id for o in other.get("/api/v1/shops/me/orders").json()["items"])
    owner = clients["seller_a"]
    assert owner.post(f"/api/v1/orders/{order_id}/shipment").status_code == 200


def test_seller_cannot_edit_another_shops_listing_or_stock(world):
    clients, products, _, _ = world
    other = clients["seller_b"]
    target = products["seller_a"]
    body = {"name": "Bị sửa", "description": "x", "category_id": "00000000-0000-0000-0000-000000000000",
            "price": 1, "quantity": 0, "images": ["https://e.x/a.jpg"], "brand": None}
    assert other.put(f"/api/v1/shops/me/products/{target}", json=body).status_code in (403, 404, 422)
    assert other.patch(f"/api/v1/shops/me/products/{target}/status", json={"status": "inactive"}).status_code in (403, 404)
    assert other.put(f"/api/v1/products/{target}/inventory", json={"quantity": 0}).status_code == 403
    with db.session_scope() as s:
        product = s.get(Product, target)
        assert (product.name, product.status, s.get(Inventory, target).quantity) == ("Hàng seller_a", "active", 9)


def test_carts_are_isolated(world):
    clients, products, _, _ = world
    a, b = clients["buyer_a"], clients["buyer_b"]
    assert b.post("/api/v1/cart/items", json={"product_id": str(products["seller_b"]), "quantity": 2}).status_code == 200
    assert a.get("/api/v1/cart").json()["groups"] == []
    removed = a.delete(f"/api/v1/cart/items/{products['seller_b']}")   # chỉ tác động lên giỏ của chính A
    assert removed.status_code in (200, 204, 404)
    assert len(b.get("/api/v1/cart").json()["groups"]) == 1


# ---------------------------------------------------------------------------------------------------
# API2 — Broken Authentication
# ---------------------------------------------------------------------------------------------------
def _b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def test_forged_and_tampered_tokens_are_rejected(world):
    clients, _, _, _ = world
    a = clients["buyer_a"]
    real = a.headers["Authorization"].split()[1]
    header, payload, signature = real.split(".")
    claims = jwt.decode(real, options={"verify_signature": False})
    escalated = f"{header}.{_b64({**claims, 'sub': clients['buyer_b_id']})}.{signature}"
    none_alg = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{payload}."
    other_key = jwt.encode(claims, "x" * 48, algorithm="HS256")
    fresh = TestClient(a.app)
    for token in (escalated, none_alg, other_key, "abc.def.ghi", real + "x"):
        r = fresh.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401, token
        assert r.headers["content-type"].startswith("application/problem+json")


def test_logged_out_token_stops_working_immediately(world):
    clients, _, _, _ = world
    a = clients["buyer_a"]
    assert a.get("/api/v1/users/me").status_code == 200
    assert a.delete("/api/v1/auth/sessions/current").status_code == 204
    assert a.get("/api/v1/users/me").status_code == 401
    assert a.get("/api/v1/orders").status_code == 401


# ---------------------------------------------------------------------------------------------------
# API3 / API5 — thuộc tính và chức năng
# ---------------------------------------------------------------------------------------------------
def test_mass_assignment_of_role_is_rejected(world):
    clients, _, _, _ = world
    fresh = TestClient(clients["buyer_a"].app)
    r = fresh.post("/api/v1/users", json={"email": f"{db.new_id()}@sec.test", "password": PASSWORD,
                                          "full_name": "Hacker", "role": "admin"})
    assert r.status_code == 422
    b = clients["buyer_b"]
    assert b.patch("/api/v1/users/me", json={"role": "admin"}).status_code == 422
    assert b.get("/api/v1/users/me").json()["role"] == "buyer"


def test_sensitive_fields_never_leave_the_server(world):
    clients, _, checkout, _ = world
    bodies = [
        clients["buyer_a"].get("/api/v1/users/me").text,
        clients["admin"].get("/api/v1/admin/users", params={"limit": 50}).text,
        clients["seller_a"].get(f"/api/v1/orders/{checkout['orders'][0]['id']}").text,
    ]
    for body in bodies:
        for secret in ("password_hash", "$2b$", "refresh_token", "token_hash", "failed_login_count"):
            assert secret not in body


def test_role_boundaries_for_functions(world):
    clients, products, _, _ = world
    buyer, seller = clients["buyer_a"], clients["seller_a"]
    assert buyer.get("/api/v1/shops/me/orders").status_code == 403
    assert buyer.post("/api/v1/admin/categories", json={"name": "Hack"}).status_code == 403
    assert seller.post("/api/v1/checkouts", headers={"Idempotency-Key": "s"}, json={}).status_code in (403, 422)
    assert seller.get("/api/v1/admin/users").status_code == 403


# ---------------------------------------------------------------------------------------------------
# Injection
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("payload", ["' OR 1=1 --", "'; DROP TABLE products; --", "%' UNION SELECT email FROM users --",
                                     "\\", "_%"])
def test_sql_metacharacters_in_search_are_treated_as_text(world, payload):
    clients, _, _, _ = world
    client = TestClient(clients["buyer_a"].app)
    for params in ({"q": payload}, {"brand": payload}):
        r = client.get("/api/v2/products", params=params)
        assert r.status_code == 200
        assert "@" not in r.text, "không lộ email người dùng"
    with db.session_scope() as s:
        assert s.query(Product).count() >= 2, "bảng products vẫn còn"
