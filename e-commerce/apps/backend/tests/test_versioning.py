"""Vòng đời phiên bản (B9): v1 deprecated có Deprecation/Sunset/Link; v2 đổi biểu diễn nhưng cùng dữ liệu."""
import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import create_app
from db import engine


@pytest.fixture(scope="module")
def product():
    owner, shop, pid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as c:
        cat = c.execute(text("SELECT id FROM categories WHERE level = 2 ORDER BY slug LIMIT 1")).scalar()
        c.execute(text("INSERT INTO users (id, email, full_name, role) VALUES (:u, :e, 'Shop', 'seller')"),
                  {"u": owner, "e": f"{owner.hex[:10]}@versiontest.local"})
        c.execute(text("INSERT INTO shops (id, owner_user_id, name, province_code) VALUES (:s, :u, 'Shop v2', '01')"),
                  {"s": shop, "u": owner})
        c.execute(text("""INSERT INTO products (id, shop_id, category_id, name, name_normalized, price)
                          VALUES (:p, :s, :c, 'Ly giữ nhiệt zz-version', 'ly giu nhiet zz-version', 123000)"""),
                  {"p": pid, "s": shop, "c": cat})
        c.execute(text("INSERT INTO inventories (product_id, quantity) VALUES (:p, 7)"), {"p": pid})
    yield pid
    with engine.begin() as c:
        c.execute(text("DELETE FROM inventories WHERE product_id = :p"), {"p": pid})
        c.execute(text("DELETE FROM products WHERE id = :p"), {"p": pid})
        c.execute(text("DELETE FROM shops WHERE id = :s"), {"s": shop})
        c.execute(text("DELETE FROM users WHERE id = :u"), {"u": owner})


def test_v1_catalog_announces_deprecation_and_successor(product):
    client = TestClient(create_app())
    for url, successor in (("/api/v1/products", "/api/v2/products"),
                           (f"/api/v1/products/{product}", f"/api/v2/products/{product}")):
        r = client.get(url)
        assert r.status_code == 200
        deprecated_at = datetime.fromtimestamp(int(r.headers["deprecation"].lstrip("@")), timezone.utc)
        sunset = parsedate_to_datetime(r.headers["sunset"])
        assert (sunset - deprecated_at).days >= 180, "báo trước ít nhất 6 tháng"
        assert f"<{successor}>; rel=\"successor-version\"" in r.headers["link"]
    assert "deprecation" not in client.get("/api/v2/products").headers
    assert "deprecation" not in client.get("/api/v1/categories").headers


def test_v2_returns_same_data_in_new_shape(product):
    client = TestClient(create_app())
    v1 = client.get("/api/v1/products", params={"q": "zz-version"}).json()
    v2 = client.get("/api/v2/products", params={"q": "zz-version"}).json()
    assert [i["id"] for i in v1["items"]] == [i["id"] for i in v2["items"]] == [str(product)]
    assert v1["items"][0]["price"] == 123000 and v2["items"][0]["price"] == {"amount": 123000, "currency": "VND"}
    assert v2["items"][0]["availability"] == {"in_stock": True, "quantity": None}
    assert v2["page"] == 1 and v2["next_page"] is None and "has_more" not in v2
    detail = client.get(f"/api/v2/products/{product}").json()
    assert detail["availability"] == {"in_stock": True, "quantity": 7} and "available_quantity" not in detail


def test_v2_paging_and_validation():
    client = TestClient(create_app())
    page = client.get("/api/v2/products", params={"limit": 1}).json()
    if page["items"]:
        assert page["next_page"] in (None, 2)
    assert client.get("/api/v2/products", params={"limit": 0}).status_code == 422
    assert client.get("/api/v2/products/khong-phai-uuid").status_code == 422


def test_deprecated_calls_are_counted_for_migration_tracking():
    client = TestClient(create_app())
    client.get("/api/v1/products")
    metrics = client.get("/metrics").text
    assert 'deprecated_api_calls_total{route="/api/v1/products"}' in metrics
