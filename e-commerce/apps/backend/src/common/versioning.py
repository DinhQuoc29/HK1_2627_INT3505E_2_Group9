"""Vòng đời phiên bản API (B9): đánh dấu endpoint v1 đã có bản thay thế ở v2.

Header theo chuẩn: `Deprecation` (RFC 9745, dạng @<unix time>), `Sunset` (RFC 8594, HTTP-date) và
`Link: <...>; rel="successor-version"`. Mỗi lần gọi endpoint cũ được đếm để theo dõi tiến độ di chuyển.
"""
from datetime import datetime, timezone
from email.utils import format_datetime

from fastapi import Response
from prometheus_client import Counter

from common.observability import REGISTRY

DEPRECATED_AT = datetime(2026, 12, 1, tzinfo=timezone.utc)
SUNSET_AT = datetime(2027, 6, 30, tzinfo=timezone.utc)
POLICY_URL = "https://github.com/DinhQuoc29/HK1_2627_INT3505E_2_Group9/blob/main/e-commerce/docs/API_Lifecycle.md"

DEPRECATED_CALLS = Counter("deprecated_api_calls_total", "Số lần gọi endpoint đã deprecated", ["route"],
                           registry=REGISTRY)


def mark_deprecated(response: Response, route: str, successor: str) -> None:
    response.headers["Deprecation"] = f"@{int(DEPRECATED_AT.timestamp())}"
    response.headers["Sunset"] = format_datetime(SUNSET_AT, usegmt=True)
    response.headers["Link"] = f'<{successor}>; rel="successor-version", <{POLICY_URL}>; rel="deprecation"'
    DEPRECATED_CALLS.labels(route).inc()
