"""Admin quản lý cây danh mục (SPEC-04) và seller đặt tồn kho (SPEC-05), kèm kiểm tra phân quyền (SPEC-03)."""
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import create_app
from db import engine

DOM = "@catadmintest.local"
PREFIX = "zz-test-cat-"


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def _account(client, role):
    email = f"{uuid.uuid4().hex[:10]}{DOM}"
    r = client.post("/api/v1/users", json={"email": email, "password": "Matkhau123", "full_name": "Test"})
    assert r.status_code == 201
    uid = r.json()["user"]["id"]
    with engine.begin() as c:
        c.execute(text("UPDATE users SET role = :r WHERE id = :u"), {"r": role, "u": uid})
    return uid, {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def actors(client):
    yield {role: _account(client, role) for role in ("admin", "buyer")}
    with engine.begin() as c:
        c.execute(text("DELETE FROM inventories WHERE product_id IN (SELECT p.id FROM products p JOIN shops s ON s.id = p.shop_id "
                       f"JOIN users u ON u.id = s.owner_user_id WHERE u.email LIKE '%{DOM}')"))
        c.execute(text("DELETE FROM products WHERE shop_id IN (SELECT s.id FROM shops s JOIN users u ON u.id = s.owner_user_id "
                       f"WHERE u.email LIKE '%{DOM}')"))
        c.execute(text(f"DELETE FROM shops WHERE owner_user_id IN (SELECT id FROM users WHERE email LIKE '%{DOM}')"))
        c.execute(text(f"DELETE FROM categories WHERE slug LIKE '{PREFIX}%' AND level = 2"))
        c.execute(text(f"DELETE FROM categories WHERE slug LIKE '{PREFIX}%'"))
        c.execute(text(f"DELETE FROM users WHERE email LIKE '%{DOM}'"))


def _slug():
    return f"{PREFIX}{uuid.uuid4().hex[:8]}"


def test_admin_builds_renames_and_moves_categories(client, actors):
    _, admin = actors["admin"]
    root = client.post("/api/v1/admin/categories", headers=admin, json={"name": "Thể thao test", "slug": _slug()})
    assert root.status_code == 201 and root.headers["location"].endswith(root.json()["id"])
    assert root.json()["level"] == 1 and root.json()["parent_id"] is None
    other = client.post("/api/v1/admin/categories", headers=admin, json={"name": "Du lịch test", "slug": _slug()}).json()
    child = client.post("/api/v1/admin/categories", headers=admin,
                        json={"name": "Bóng đá", "slug": _slug(), "parent_id": root.json()["id"]}).json()
    assert child["level"] == 2 and child["parent_id"] == root.json()["id"]

    renamed = client.patch(f"/api/v1/admin/categories/{root.json()['id']}", headers=admin, json={"name": "Thể thao mới"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Thể thao mới"
    moved = client.patch(f"/api/v1/admin/categories/{child['id']}", headers=admin, json={"parent_id": other["id"]})
    assert moved.status_code == 200 and moved.json()["parent_id"] == other["id"] and moved.json()["id"] == child["id"]

    tree = client.get("/api/v1/categories").json()
    paths = {(g["name"], c["slug"]) for g in tree for c in g["children"]}
    assert ("Du lịch test", child["slug"]) in paths, "trang mua hàng thấy ngay đường dẫn mới"

    listed = client.get("/api/v1/admin/categories", headers=admin).json()
    assert any(c["id"] == other["id"] and c["child_count"] == 1 for c in listed)


def test_tree_rules_prevent_cycles_depth_and_duplicates(client, actors):
    _, admin = actors["admin"]
    root = client.post("/api/v1/admin/categories", headers=admin, json={"name": "Gốc", "slug": _slug()}).json()
    child = client.post("/api/v1/admin/categories", headers=admin,
                        json={"name": "Con", "slug": _slug(), "parent_id": root["id"]}).json()
    url = f"/api/v1/admin/categories/{root['id']}"
    assert client.patch(url, headers=admin, json={"parent_id": child["id"]}).status_code == 409   # dưới con của nó
    assert client.patch(url, headers=admin, json={"parent_id": root["id"]}).status_code == 409    # cha của chính nó
    grandchild = client.post("/api/v1/admin/categories", headers=admin,
                             json={"name": "Cháu", "slug": _slug(), "parent_id": child["id"]})
    assert grandchild.status_code == 409
    dup = client.post("/api/v1/admin/categories", headers=admin,
                      json={"name": "Con", "slug": _slug(), "parent_id": root["id"]})
    assert dup.status_code == 409 and dup.json()["type"] == "/problems/category-name-taken"
    missing_parent = client.post("/api/v1/admin/categories", headers=admin,
                                 json={"name": "X", "slug": _slug(), "parent_id": str(uuid.uuid4())})
    assert missing_parent.status_code == 422
    assert client.delete(url, headers=admin).status_code == 409                 # còn danh mục con
    assert client.delete(f"/api/v1/admin/categories/{child['id']}", headers=admin).status_code == 204
    assert client.delete(url, headers=admin).status_code == 204
    assert client.delete(url, headers=admin).status_code == 404
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM categories WHERE id = :i"), {"i": root["id"]}).scalar() == 0


@pytest.mark.parametrize("body", [{}, {"name": "a"}, {"name": "Tên", "slug": "Có Dấu"}, {"name": "x" * 101}, {"nam": "x"}])
def test_invalid_category_payloads(client, actors, body):
    _, admin = actors["admin"]
    method = client.patch if body == {} else client.post
    url = f"/api/v1/admin/categories/{uuid.uuid4()}" if body == {} else "/api/v1/admin/categories"
    assert method(url, headers=admin, json=body).status_code == 422


def test_only_admins_manage_categories(client, actors):
    _, buyer = actors["buyer"]
    assert client.get("/api/v1/admin/categories").status_code == 401
    assert client.get("/api/v1/admin/categories", headers=buyer).status_code == 403
    r = client.post("/api/v1/admin/categories", headers=buyer, json={"name": "Hack", "slug": _slug()})
    assert r.status_code == 403
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM categories WHERE name = 'Hack'")).scalar() == 0


# ---------------------------------------------------------------------------------------------------
# Tồn kho
# ---------------------------------------------------------------------------------------------------
def _seller_with_product(client):
    uid, h = _account(client, "seller")
    shop, product = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as c:
        category = c.execute(text("SELECT id FROM categories WHERE level = 2 ORDER BY slug LIMIT 1")).scalar()
        c.execute(text("INSERT INTO shops (id, owner_user_id, name, province_code) VALUES (:s, :u, 'Shop test', '01')"),
                  {"s": shop, "u": uid})
        c.execute(text("""INSERT INTO products (id, shop_id, category_id, name, name_normalized, price)
                          VALUES (:p, :s, :c, 'Sản phẩm', 'san pham', 1000)"""), {"p": product, "s": shop, "c": category})
        c.execute(text("INSERT INTO inventories (product_id, quantity) VALUES (:p, 5)"), {"p": product})
    return h, product


def test_seller_reads_and_sets_own_stock(client, actors):
    h, product = _seller_with_product(client)
    url = f"/api/v1/products/{product}/inventory"
    r = client.get(url, headers=h)
    assert r.status_code == 200 and r.json()["quantity"] == 5 and r.json()["product_id"] == str(product)
    r = client.put(url, headers=h, json={"quantity": 0})
    assert r.status_code == 200 and r.json()["quantity"] == 0
    detail = client.get(f"/api/v1/products/{product}").json()
    assert detail["in_stock"] is False, "tồn 0 thì không còn bán được"
    for bad in ({"quantity": -1}, {"quantity": 1.5}, {}, {"quantity": 1, "x": 1}):
        assert client.put(url, headers=h, json=bad).status_code == 422


def test_stock_is_scoped_to_the_owning_shop(client, actors):
    owner, product = _seller_with_product(client)
    intruder, _ = _seller_with_product(client)
    _, buyer = actors["buyer"]
    url = f"/api/v1/products/{product}/inventory"
    assert client.put(url, headers=intruder, json={"quantity": 999}).status_code == 403
    assert client.get(url, headers=intruder).status_code == 403
    assert client.put(url, headers=buyer, json={"quantity": 999}).status_code == 403
    assert client.put(url, json={"quantity": 999}).status_code == 401
    assert client.get(f"/api/v1/products/{uuid.uuid4()}/inventory", headers=owner).status_code == 404
    assert client.get(url, headers=owner).json()["quantity"] == 5, "yêu cầu bị từ chối không đổi dữ liệu"
