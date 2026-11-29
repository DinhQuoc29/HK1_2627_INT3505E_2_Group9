"""Endpoint Phổ biến (/api/v1/recommendations): công khai, khách cũng dùng được."""
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from accounts.authentication import current_auth, get_settings
from accounts.preferences import personalization_enabled
from config import Settings
from db import session_scope
from discovery.popular import service
from discovery.popular.schema import PopularProductOut, RecommendationListOut

router = APIRouter(prefix="/api/v1/recommendations")
MAX_PRICE = 9_007_199_254_740_991
_bearer = HTTPBearer(auto_error=False)


def optional_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    st: Settings = Depends(get_settings),
) -> uuid.UUID | None:
    """Có token thì phải hợp lệ (401 như các API khác); không có token thì là khách."""
    return None if creds is None else current_auth(creds, st).user.id


def _session_id(raw: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw) if raw else None
    except ValueError:
        return None                         # header rác: bỏ qua, không làm hỏng trang chủ


def _respond(s, response: Response, placement: str, picked, limit: int, started: float,
             user_id, session_id, max_price) -> RecommendationListOut:
    items = service.cards(s, picked)
    # Người tắt cá nhân hóa: không gắn lượt hiển thị với tài khoản (log vẫn dùng đo chất lượng chung).
    log_user = user_id if user_id and personalization_enabled(s, user_id) else None
    request_id = service.log_request(
        s, placement=placement, items=items, requested=limit, started=started,
        user_id=log_user, session_id=session_id, max_price=max_price,
    )
    response.headers["Cache-Control"] = "no-store"
    return RecommendationListOut(
        request_id=request_id, placement=placement, computed_at=service.computed_at(s),
        items=[PopularProductOut(**card.model_dump(), score=round(score, 4)) for card, score in items],
    )


@router.get("/popular", response_model=RecommendationListOut)
def popular_products(
    response: Response,
    limit: int = Query(20, ge=1, le=service.MAX_LIMIT),
    max_price: int | None = Query(None, ge=1, le=MAX_PRICE),
    category: str | None = Query(None, min_length=1, max_length=120, pattern=r"^[^\x00]+$"),
    x_session_id: str | None = Header(None, max_length=64),
    user_id: uuid.UUID | None = Depends(optional_user),
):
    started = time.perf_counter()
    with session_scope() as s:
        picked = service.popular(s, limit, max_price=max_price, category=category)
        return _respond(s, response, "popular", picked, limit, started, user_id, _session_id(x_session_id),
                        max_price)


@router.get("/new-user", response_model=RecommendationListOut)
def new_user_products(
    response: Response,
    limit: int = Query(20, ge=1, le=service.MAX_LIMIT),
    max_price: int | None = Query(None, ge=1, le=MAX_PRICE),
    x_session_id: str | None = Header(None, max_length=64),
    user_id: uuid.UUID | None = Depends(optional_user),
):
    started = time.perf_counter()
    session_id = _session_id(x_session_id)
    viewer = user_id or session_id
    # Cùng người trong cùng ngày thấy cùng bộ danh mục; khách không có session thì ngẫu nhiên mỗi lần.
    seed = f"{viewer}:{datetime.now(timezone.utc):%Y-%m-%d}" if viewer else None
    with session_scope() as s:
        picked = service.new_user_mix(s, limit, max_price=max_price, seed=seed)
        return _respond(s, response, "new_user", picked, limit, started, user_id, session_id, max_price)
