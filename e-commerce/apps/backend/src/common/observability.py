"""Quan sát hệ thống (B10 — Monitoring): request id, log JSON có cấu trúc, RED metrics cho Prometheus.

- Mỗi request có `X-Request-ID` (nhận từ client nếu hợp lệ, không thì tự sinh), trả lại trong response và
  gắn vào mọi dòng log trong request đó (contextvar).
- Một dòng log `http_request` cho mỗi request: method, route (mẫu đường dẫn, không chứa id cụ thể), status,
  duration_ms. Không ghi query string, body hay header Authorization để tránh lộ dữ liệu cá nhân.
- Metrics: http_requests_total{method,route,status}, http_request_duration_seconds{method,route},
  http_requests_in_progress, cùng metric nghiệp vụ (checkout, gợi ý).
"""
import contextvars
import json
import logging
import re
import time
import uuid

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

REGISTRY = CollectorRegistry(auto_describe=True)
REQUESTS = Counter("http_requests_total", "Số request HTTP", ["method", "route", "status"], registry=REGISTRY)
LATENCY = Histogram(
    "http_request_duration_seconds", "Thời gian xử lý request", ["method", "route"], registry=REGISTRY,
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
IN_PROGRESS = Gauge("http_requests_in_progress", "Request đang xử lý", registry=REGISTRY)
CHECKOUTS = Counter("checkouts_total", "Kết quả xác nhận mua", ["outcome"], registry=REGISTRY)
RECOMMENDATIONS = Counter("recommendations_total", "Danh sách gợi ý đã trả", ["placement", "source", "fallback_reason"],
                          registry=REGISTRY)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname, "logger": record.name, "msg": record.getMessage(),
        }
        rid = request_id_var.get()
        if rid:
            entry["request_id"] = rid
        extra = getattr(record, "fields", None)
        if extra:
            entry.update(extra)
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    for name in ("accounts", "app", "access"):
        logger = logging.getLogger(name)
        logger.handlers = [handler]
        logger.setLevel(logging.INFO)
        logger.propagate = False


access_log = logging.getLogger("access")


def _route_template(scope: Scope) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None)
    return path or "unmatched"


class ObservabilityMiddleware:
    """ASGI middleware thuần (không đệm body) nên đo đúng cả response streaming."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope.get("headers") or []).get(b"x-request-id", b"").decode("latin-1")
        rid = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        started = time.perf_counter()
        status = {"code": 500}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                headers = list(message.get("headers") or [])
                headers.append((b"x-request-id", rid.encode()))
                message["headers"] = headers
            await send(message)

        IN_PROGRESS.inc()
        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            IN_PROGRESS.dec()
            elapsed = time.perf_counter() - started
            route = _route_template(scope)
            if route not in ("/metrics", "/healthz", "/readyz"):
                REQUESTS.labels(scope["method"], route, str(status["code"])).inc()
                LATENCY.labels(scope["method"], route).observe(elapsed)
                access_log.info("http_request", extra={"fields": {
                    "method": scope["method"], "route": route, "status": status["code"],
                    "duration_ms": round(elapsed * 1000, 1),
                }})
            request_id_var.reset(token)


def metrics_payload() -> tuple[bytes, str]:
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
