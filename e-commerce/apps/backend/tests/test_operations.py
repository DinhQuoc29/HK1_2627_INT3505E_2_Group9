"""Vận hành và bảo mật tầng HTTP (B10): request id, log, header bảo mật, giới hạn tốc độ, readiness, metrics, CORS."""
import json
import logging
import uuid

from fastapi.testclient import TestClient

from app import create_app


def test_request_id_is_echoed_or_generated_and_logged(caplog):
    client = TestClient(create_app())
    given = "abc12345-trace"
    r = client.get("/api/v1/categories", headers={"X-Request-ID": given})
    assert r.headers["x-request-id"] == given
    generated = client.get("/api/v1/categories", headers={"X-Request-ID": "x"}).headers["x-request-id"]
    assert generated != "x" and len(generated) == 32, "id không hợp lệ thì tự sinh"


def test_access_log_is_json_without_query_or_ids(capsys):
    client = TestClient(create_app())
    product = uuid.uuid4()
    client.get(f"/api/v1/products/{product}", params={"q": "bí mật"})
    lines = [json.loads(line) for line in capsys.readouterr().err.splitlines() if line.startswith("{")]
    access = [line for line in lines if line.get("logger") == "access"]
    assert access, "phải có dòng log truy cập dạng JSON"
    entry = access[-1]
    assert entry["route"] == "/api/v1/products/{product_id}" and entry["status"] == 404
    assert {"request_id", "duration_ms", "method", "ts"} <= set(entry)
    assert str(product) not in json.dumps(entry) and "bí mật" not in json.dumps(entry, ensure_ascii=False)


def test_security_headers_on_api_and_relaxed_csp_on_docs():
    client = TestClient(create_app())
    r = client.get("/api/v1/categories")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["content-security-policy"].startswith("default-src 'none'")
    assert "strict-transport-security" not in r.headers
    assert "content-security-policy" not in client.get("/api/v1/docs").headers
    secure = TestClient(create_app(cookie_secure=True)).get("/api/v1/categories")
    assert "max-age" in secure.headers["strict-transport-security"]
    problem = client.get("/api/v1/users/me")
    assert problem.status_code == 401 and problem.headers["x-content-type-options"] == "nosniff"


def test_oversized_body_is_rejected_before_parsing():
    client = TestClient(create_app())
    r = client.post("/api/v1/auth/sessions", content=b"{" + b" " * 1_100_000 + b"}",
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and r.headers["content-type"].startswith("application/problem+json")


def test_global_rate_limit_per_client_with_headers():
    client = TestClient(create_app(api_rate_limit_per_minute=3))
    codes = [client.get("/api/v1/categories") for _ in range(4)]
    assert [r.status_code for r in codes] == [200, 200, 200, 429]
    assert codes[0].headers["x-ratelimit-limit"] == "3" and codes[2].headers["x-ratelimit-remaining"] == "0"
    blocked = codes[3]
    assert int(blocked.headers["retry-after"]) >= 1 and blocked.json()["type"] == "/problems/rate-limited"
    assert client.get("/healthz").status_code == 200, "health check không bị giới hạn"


def test_rate_limit_keys_authenticated_users_separately():
    client = TestClient(create_app(api_rate_limit_per_minute=3, rate_limit_per_minute=0))
    r = client.post("/api/v1/users", json={"email": f"{uuid.uuid4().hex[:10]}@opstest.local",
                                           "password": "Matkhau123", "full_name": "Ops"})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    client.get("/api/v1/categories")
    client.get("/api/v1/categories")          # IP đã dùng hết 3 lượt
    assert client.get("/api/v1/categories").status_code == 429
    assert client.get("/api/v1/users/me", headers=h).status_code == 200, "người dùng có hạn mức riêng"
    from db import engine
    from sqlalchemy import text
    with engine.begin() as c:
        c.execute(text("DELETE FROM users WHERE email LIKE '%@opstest.local'"))


def test_readiness_reports_dependencies():
    r = TestClient(create_app()).get("/readyz")
    assert r.status_code == 200 and r.json() == {"status": "ready", "checks": {"database": "ok", "migrations": "ok"}}


def test_metrics_are_exposed_to_internal_scrapers_only():
    client = TestClient(create_app())
    client.get("/api/v1/categories")
    r = client.get("/metrics")
    assert r.status_code == 200 and 'route="/api/v1/categories"' in r.text
    assert "http_request_duration_seconds_bucket" in r.text
    guarded = TestClient(create_app(metrics_token="s3cret-token"))
    assert guarded.get("/metrics").status_code == 403
    assert guarded.get("/metrics", headers={"Authorization": "Bearer s3cret-token"}).status_code == 200


def test_cors_only_for_configured_origins():
    client = TestClient(create_app(cors_origins="https://shop.example.com"))
    ok = client.options("/api/v1/products", headers={"Origin": "https://shop.example.com",
                                                     "Access-Control-Request-Method": "GET"})
    assert ok.headers["access-control-allow-origin"] == "https://shop.example.com"
    bad = client.options("/api/v1/products", headers={"Origin": "https://evil.example.com",
                                                      "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers
    plain = TestClient(create_app()).get("/api/v1/categories", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in plain.headers
