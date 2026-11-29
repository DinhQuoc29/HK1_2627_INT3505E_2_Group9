"""Gợi ý trang chủ và sản phẩm tương tự. Công khai: khách cũng dùng được (nhận danh sách Phổ biến)."""
import time
import uuid

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from accounts.authentication import CurrentAuth, optional_auth
from accounts.preferences import personalization_enabled
from common.observability import RECOMMENDATIONS
from db import session_scope
from discovery.popular import service as popular
from discovery.popular.routes import MAX_PRICE, _session_id
from discovery.popular.schema import PopularProductOut
from discovery.recommendations import service
from discovery.recommendations.schema import RecommendationOut

router = APIRouter(prefix="/api/v1")


def _respond(s, response: Response, placement: str, result: service.Result, limit: int, started: float,
             user_id, session_id, max_price, context_product_id=None) -> RecommendationOut:
    items = popular.cards(s, result.items)
    RECOMMENDATIONS.labels(placement, result.source, result.fallback_reason or "none").inc()
    log_user = user_id if user_id and personalization_enabled(s, user_id) else None
    request_id = popular.log_request(
        s, placement=placement, items=items, requested=limit, started=started, user_id=log_user,
        session_id=session_id, max_price=max_price, fallback_reason=result.fallback_reason,
        context_product_id=context_product_id, source=result.source, model_version=result.model_version,
    )
    response.headers["Cache-Control"] = "no-store"
    return RecommendationOut(
        request_id=request_id, placement=placement, source=result.source, fallback_reason=result.fallback_reason,
        model_version=result.model_version, computed_at=popular.computed_at(s),
        items=[PopularProductOut(**card.model_dump(), score=round(score, 4)) for card, score in items],
    )


@router.get("/recommendations/home", response_model=RecommendationOut)
def home_recommendations(
    request: Request,
    response: Response,
    limit: int = Query(20, ge=1, le=popular.MAX_LIMIT),
    max_price: int | None = Query(None, ge=1, le=MAX_PRICE),
    x_session_id: str | None = Header(None, max_length=64),
    auth: CurrentAuth | None = Depends(optional_auth),
):
    started = time.perf_counter()
    user_id = auth.user.id if auth else None
    timeout_ms = request.app.state.settings.recommendation_timeout_ms
    with session_scope() as s:
        result = service.home(s, user_id, limit, max_price, timeout_ms)
        return _respond(s, response, "home", result, limit, started, user_id, _session_id(x_session_id), max_price)


@router.get("/products/{product_id}/similar", response_model=RecommendationOut)
def similar_products(
    product_id: uuid.UUID,
    response: Response,
    limit: int = Query(12, ge=1, le=popular.MAX_LIMIT),
    max_price: int | None = Query(None, ge=1, le=MAX_PRICE),
    x_session_id: str | None = Header(None, max_length=64),
    auth: CurrentAuth | None = Depends(optional_auth),
):
    started = time.perf_counter()
    user_id = auth.user.id if auth else None
    with session_scope() as s:
        result = service.similar(s, product_id, limit, max_price)
        return _respond(s, response, "similar", result, limit, started, user_id, _session_id(x_session_id),
                        max_price, context_product_id=product_id)
