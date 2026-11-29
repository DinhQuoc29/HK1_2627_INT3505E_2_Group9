"""Giới hạn tốc độ theo IP (cửa sổ trượt, trong bộ nhớ tiến trình).

Phù hợp một tiến trình (modular monolith, không Redis). Không tin header X-Forwarded-For.
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from common.errors import ProblemError


class SlidingWindowLimiter:
    def __init__(self, window_seconds: int = 60):
        self.window = window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _purge(self, now: float) -> None:
        """Bỏ các khóa đã hết hạn để bộ nhớ không tăng mãi theo số IP/người dùng."""
        if len(self._hits) < 10_000:
            return
        for key in [k for k, q in self._hits.items() if not q or now - q[-1] >= self.window]:
            del self._hits[key]

    def remaining(self, key: str, limit: int) -> int:
        with self._lock:
            return max(0, limit - len(self._hits.get(key, ())))

    def hit(self, key: str, limit: int) -> int:
        """Ghi một lượt; trả 0 nếu cho phép, ngược lại số giây phải chờ."""
        now = time.monotonic()
        with self._lock:
            self._purge(now)
            q = self._hits[key]
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= limit:
                return max(1, int(self.window - (now - q[0])) + 1)
            q.append(now)
            return 0


def rate_limited(scope: str, setting: str = "rate_limit_per_minute"):
    """Dependency FastAPI: giới hạn số request mỗi IP mỗi phút cho mỗi scope (0 = tắt).

    `setting` là tên trường trong Settings chứa ngưỡng (mặc định dùng ngưỡng của đăng ký/đăng nhập).
    """

    def dependency(request: Request) -> None:
        limit = getattr(request.app.state.settings, setting)
        if limit <= 0:
            return
        ip = request.client.host if request.client else "unknown"
        wait = request.app.state.limiter.hit(f"{scope}:{ip}", limit)
        if wait:
            raise ProblemError(
                429, "rate-limited", "Bạn thao tác quá nhanh. Vui lòng thử lại sau ít phút.",
                headers={"Retry-After": str(wait)},
            )

    return dependency
