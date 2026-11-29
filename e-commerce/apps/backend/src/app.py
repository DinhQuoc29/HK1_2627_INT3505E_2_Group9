"""Application factory. Chạy dev (từ thư mục src/): uvicorn app:create_app --factory --port 5000 --reload"""
import ipaddress
import logging
import pathlib

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from sqlalchemy import text

import accounts.model  # noqa: F401  (đăng ký model)
import sellers.model  # noqa: F401
from common.errors import ProblemError, problem_response, register_error_handlers
from common.observability import ObservabilityMiddleware, metrics_payload, setup_logging
from common.ratelimit import SlidingWindowLimiter
from common.security import SecurityMiddleware
from config import Settings
from db import session_scope
from mailer import build_mailer

ROOT = pathlib.Path(__file__).resolve().parent.parent


def create_app(**overrides) -> FastAPI:
    import db  # noqa: F401  (nạp .env trước khi đọc cấu hình)

    settings = Settings.from_env(**overrides)
    settings.validate()
    setup_logging()

    # Tài liệu API là openapi.yaml viết trước (design-first); tắt trang tự sinh để chỉ có một nguồn sự thật.
    app = FastAPI(title="E-commerce API", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.limiter = SlidingWindowLimiter()
    app.state.mailer = build_mailer(settings)
    register_error_handlers(app)
    # Thứ tự: middleware thêm sau bọc ngoài cùng. Observability ngoài cùng để đo cả request bị chặn 429/413.
    if settings.cors_origins.strip():
        app.add_middleware(
            CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
            allow_credentials=True, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Session-Id", "X-Request-ID"],
            expose_headers=["X-Request-ID", "Location", "Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining",
                            "Deprecation", "Sunset", "Link"],
        )
    app.add_middleware(SecurityMiddleware, settings=settings, limiter=SlidingWindowLimiter())
    app.add_middleware(ObservabilityMiddleware)

    from accounts.routes import router as accounts_router

    app.include_router(accounts_router)
    from catalog.routes import router as catalog_router

    app.include_router(catalog_router)
    from sellers.routes import router as sellers_router

    app.include_router(sellers_router)
    from orders.routes import router as orders_router

    app.include_router(orders_router)
    from cart.routes import router as cart_router

    app.include_router(cart_router)
    from discovery.popular.routes import router as popular_router

    app.include_router(popular_router)
    from discovery.recommendations.routes import router as recommendations_router

    app.include_router(recommendations_router)
    from discovery.activity.routes import router as activity_router

    app.include_router(activity_router)
    from reviews.routes import router as reviews_router

    app.include_router(reviews_router)
    from catalog.v2 import router as catalog_v2_router

    app.include_router(catalog_v2_router)

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        """Liveness: tiến trình còn sống (không kiểm tra phụ thuộc)."""
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz():
        """Readiness: sẵn sàng nhận request khi DB trả lời và schema đã migrate tới bản mới nhất."""
        checks = {}
        try:
            with session_scope() as s:
                s.execute(text("SELECT 1"))
                checks["database"] = "ok"
                applied = set(s.scalars(text("SELECT version FROM schema_migrations")))
            expected = {p.name[:3] for p in (ROOT / "migrations").glob("[0-9][0-9][0-9]_*.sql")}
            missing = sorted(expected - applied)
            checks["migrations"] = "ok" if not missing else f"missing {','.join(missing)}"
        except Exception as exc:  # noqa: BLE001 - báo lỗi phụ thuộc, không lộ chi tiết
            checks.setdefault("database", "unavailable")
            checks.setdefault("migrations", "unknown")
            logging.getLogger("app").warning("readiness_failed: %s", type(exc).__name__)
        ready = all(v == "ok" for v in checks.values())
        return JSONResponse({"status": "ready" if ready else "not_ready", "checks": checks},
                            status_code=200 if ready else 503)

    @app.get("/metrics", include_in_schema=False)
    def metrics(request: Request):
        """Prometheus scrape. Chỉ cho mạng nội bộ, hoặc gửi Authorization: Bearer <METRICS_TOKEN>."""
        token = settings.metrics_token
        auth = request.headers.get("authorization", "")
        host = request.client.host if request.client else ""
        try:
            internal = ipaddress.ip_address(host).is_private or ipaddress.ip_address(host).is_loopback
        except ValueError:
            internal = host == "testclient"
        if not ((token and auth == f"Bearer {token}") or (not token and internal)):
            return problem_response(ProblemError(403, "forbidden", "Endpoint chỉ dành cho hệ thống giám sát."), request)
        body, content_type = metrics_payload()
        return Response(body, media_type=content_type)

    @app.get("/api/v1/openapi.yaml", include_in_schema=False)
    def openapi_spec():
        return FileResponse(ROOT / "openapi.yaml", media_type="application/yaml")

    @app.get("/api/v1/docs", include_in_schema=False)
    def swagger_ui():
        return HTMLResponse(
            "<!doctype html><title>API docs</title>"
            '<link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css">'
            '<div id="ui"></div><script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>'
            '<script>SwaggerUIBundle({url:"/api/v1/openapi.yaml",dom_id:"#ui"})</script>'
        )

    return app
