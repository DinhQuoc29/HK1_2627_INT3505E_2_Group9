"""Contract test phía response (B8 — "OpenAPI là single source of truth"): body thật phải khớp schema trong
openapi.yaml cho cả happy path và lỗi. Phát hiện sớm việc đổi tên/xóa trường làm vỡ client.
"""
import pathlib
import uuid

import pytest
import yaml
from fastapi.testclient import TestClient
from openapi_schema_validator import OAS30Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT4
from sqlalchemy import text

from app import create_app
from db import engine

DOM = "@schematest.local"


def _rewrite_refs(node):
    """Đổi '#/components/...' thành 'spec#/components/...' để resolver tìm trong registry."""
    if isinstance(node, dict):
        return {k: ("spec#" + v[1:] if k == "$ref" and v.startswith("#/") else _rewrite_refs(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [_rewrite_refs(v) for v in node]
    return node


SPEC = _rewrite_refs(yaml.safe_load(
    (pathlib.Path(__file__).resolve().parent.parent / "openapi.yaml").read_text(encoding="utf-8")))
REGISTRY = Registry().with_resource("spec", Resource.from_contents(SPEC, default_specification=DRAFT4))


def _schema_for(method: str, path: str, status: int) -> dict:
    resp = SPEC["paths"][path][method]["responses"][str(status)]
    if "$ref" in resp:
        resp = SPEC["components"]["responses"][resp["$ref"].split("/")[-1]]
    content = resp["content"]
    return content["application/json" if "application/json" in content else "application/problem+json"]["schema"]


def assert_matches(response, method: str, path: str):
    OAS30Validator(_schema_for(method, path, response.status_code), registry=REGISTRY).validate(response.json())


@pytest.fixture(scope="module")
def client():
    yield TestClient(create_app())
    with engine.begin() as c:
        c.execute(text(f"DELETE FROM recommendation_requests WHERE user_id IN (SELECT id FROM users WHERE email LIKE '%{DOM}')"))
        c.execute(text(f"DELETE FROM auth_sessions WHERE user_id IN (SELECT id FROM users WHERE email LIKE '%{DOM}')"))
        c.execute(text(f"DELETE FROM users WHERE email LIKE '%{DOM}'"))


@pytest.fixture(scope="module")
def buyer(client):
    r = client.post("/api/v1/users", json={"email": f"{uuid.uuid4().hex[:10]}{DOM}", "password": "Matkhau123",
                                           "full_name": "Schema"})
    assert_matches(r, "post", "/api/v1/users")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.mark.parametrize("path, spec_path", [
    ("/api/v1/categories", "/api/v1/categories"),
    ("/api/v1/provinces", "/api/v1/provinces"),
    ("/api/v1/products?limit=3", "/api/v1/products"),
    ("/api/v2/products?limit=3", "/api/v2/products"),
    ("/api/v1/recommendations/popular?limit=3", "/api/v1/recommendations/popular"),
    ("/api/v1/recommendations/home?limit=3", "/api/v1/recommendations/home"),
])
def test_public_reads_match_schema(client, path, spec_path):
    r = client.get(path)
    assert r.status_code == 200
    assert_matches(r, "get", spec_path)


def test_authenticated_reads_match_schema(client, buyer):
    for path in ("/api/v1/users/me", "/api/v1/cart", "/api/v1/orders", "/api/v1/users/me/reviews",
                 "/api/v1/users/me/privacy-settings"):
        r = client.get(path, headers=buyer)
        assert r.status_code == 200, path
        assert_matches(r, "get", path)
    r = client.get("/api/v1/recommendations/home", headers=buyer)
    assert_matches(r, "get", "/api/v1/recommendations/home")


def test_errors_match_problem_schema(client, buyer):
    assert_matches(client.get("/api/v1/users/me"), "get", "/api/v1/users/me")                     # 401
    assert_matches(client.get("/api/v1/admin/users", headers=buyer), "get", "/api/v1/admin/users")  # 403
    r = client.get(f"/api/v2/products/{uuid.uuid4()}")
    assert r.status_code == 404
    assert_matches(r, "get", "/api/v2/products/{product_id}")
    r = client.post("/api/v1/users", json={"email": "sai", "password": "x", "full_name": ""})
    assert r.status_code == 422
    assert_matches(r, "post", "/api/v1/users")


def test_events_and_product_detail_match_schema(client):
    event_id = uuid.uuid4()
    r = client.post("/api/v1/events", headers={"X-Session-Id": str(uuid.uuid4())},
                    json={"events": [{"client_event_id": str(event_id), "event_type": "search", "search_query": "ao"}]})
    assert r.status_code == 202
    assert_matches(r, "post", "/api/v1/events")

    owner, shop, product = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("DELETE FROM behavior_events WHERE client_event_id = :i"), {"i": event_id})
        cat = c.execute(text("SELECT id FROM categories WHERE level = 2 ORDER BY slug LIMIT 1")).scalar()
        c.execute(text("INSERT INTO users (id, email, full_name, role) VALUES (:u, :e, 'Shop', 'seller')"),
                  {"u": owner, "e": f"{owner.hex[:10]}{DOM}"})
        c.execute(text("INSERT INTO shops (id, owner_user_id, name, province_code) VALUES (:s, :u, 'Shop', '01')"),
                  {"s": shop, "u": owner})
        c.execute(text("""INSERT INTO products (id, shop_id, category_id, name, name_normalized, brand, price)
                          VALUES (:p, :s, :c, 'Bình nước', 'binh nuoc', 'Lock', 99000)"""), {"p": product, "s": shop, "c": cat})
        c.execute(text("INSERT INTO product_images (id, product_id, url, position) VALUES (:i, :p, 'https://e.x/a.jpg', 0)"),
                  {"i": uuid.uuid4(), "p": product})
        c.execute(text("INSERT INTO inventories (product_id, quantity) VALUES (:p, 3)"), {"p": product})
    try:
        for version in ("v1", "v2"):
            r = client.get(f"/api/{version}/products/{product}")
            assert r.status_code == 200
            assert_matches(r, "get", f"/api/{version}/products/{{product_id}}")
        assert_matches(client.get(f"/api/v1/products/{product}/similar"), "get", "/api/v1/products/{product_id}/similar")
        assert_matches(client.get(f"/api/v1/products/{product}/reviews"), "get", "/api/v1/products/{product_id}/reviews")
    finally:
        with engine.begin() as c:
            c.execute(text("""DELETE FROM recommendation_requests WHERE context_product_id = :p"""), {"p": product})
            for table in ("product_images", "inventories"):
                c.execute(text(f"DELETE FROM {table} WHERE product_id = :p"), {"p": product})
            c.execute(text("DELETE FROM products WHERE id = :p"), {"p": product})
            c.execute(text("DELETE FROM shops WHERE id = :s"), {"s": shop})
