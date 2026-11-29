"""Bảo vệ API khi chạy thật (B10 — Security, OWASP API Top 10 2023).

- Header bảo mật cho mọi response (API8 Security Misconfiguration).
- Giới hạn tốc độ chung cho /api (API4 Unrestricted Resource Consumption): khóa theo người dùng nếu access
  token hợp lệ, không thì theo IP; trả 429 problem+json kèm Retry-After và X-RateLimit-*.
- Giới hạn kích thước body (mặc định 1 MB) để chặn request quá lớn trước khi parse JSON.
"""
import json
import math

import jwt
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from common.errors import PROBLEM_JSON

API_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-site"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
]
API_CSP = (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'")
HSTS = (b"strict-transport-security", b"max-age=31536000; includeSubDomains")
MAX_BODY_BYTES = 1_048_576


def _problem(status: int, slug: str, title: str, detail: str, path: str, headers: list) -> tuple[dict, bytes]:
    body = json.dumps({"type": f"/problems/{slug}", "title": title, "status": status, "detail": detail,
                       "instance": path}, ensure_ascii=False).encode()
    start = {"type": "http.response.start", "status": status,
             "headers": [(b"content-type", PROBLEM_JSON.encode()), (b"content-length", str(len(body)).encode()), *headers]}
    return start, body


class SecurityMiddleware:
    def __init__(self, app: ASGIApp, *, settings, limiter) -> None:
        self.app = app
        self.settings = settings
        self.limiter = limiter

    def _client_key(self, scope: Scope) -> str:
        headers = dict(scope.get("headers") or [])
        auth = headers.get(b"authorization", b"").decode("latin-1")
        if auth.lower().startswith("bearer "):
            try:
                claims = jwt.decode(auth[7:], self.settings.jwt_secret_key, algorithms=[self.settings.jwt_algorithm])
                return f"u:{claims['sub']}"
            except (jwt.InvalidTokenError, KeyError):
                pass
        client = scope.get("client")
        return f"ip:{client[0] if client else 'unknown'}"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        is_docs = path.endswith("/docs")
        extra = list(API_HEADERS)
        if not is_docs:
            extra.append(API_CSP)
        if self.settings.cookie_secure:
            extra.append(HSTS)

        headers = dict(scope.get("headers") or [])
        length = headers.get(b"content-length")
        if length is not None and length.isdigit() and int(length) > MAX_BODY_BYTES:
            start, body = _problem(413, "payload-too-large", "Content Too Large",
                                   "Body vượt quá 1 MB.", path, extra)
            await send(start)
            await send({"type": "http.response.body", "body": body})
            return

        limit = self.settings.api_rate_limit_per_minute
        rate_headers = []
        if limit > 0 and path.startswith("/api/"):
            key = self._client_key(scope)
            wait = self.limiter.hit(f"api:{key}", limit)
            remaining = self.limiter.remaining(f"api:{key}", limit)
            rate_headers = [(b"x-ratelimit-limit", str(limit).encode()),
                            (b"x-ratelimit-remaining", str(remaining).encode())]
            if wait:
                start, body = _problem(429, "rate-limited", "Too Many Requests",
                                       "Bạn gửi quá nhiều yêu cầu. Vui lòng thử lại sau.", path,
                                       [*extra, *rate_headers, (b"retry-after", str(math.ceil(wait)).encode())])
                await send(start)
                await send({"type": "http.response.body", "body": body})
                return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers") or []}
                message["headers"] = [*(message.get("headers") or []),
                                      *[(k, v) for k, v in [*extra, *rate_headers] if k not in existing]]
            await send(message)

        await self.app(scope, receive, send_wrapper)
