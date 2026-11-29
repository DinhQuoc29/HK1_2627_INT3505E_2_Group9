"""Đánh giá sản phẩm (/api/v1)."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from accounts.authentication import CurrentAuth, current_auth
from accounts.permissions import require_role
from db import session_scope
from reviews import service
from reviews.schema import ReviewOut, ReviewPage, ReviewRequest, ReviewUpdateRequest, ReviewVisibilityRequest

router = APIRouter(prefix="/api/v1")
Limit = Annotated[int, Query(ge=1, le=100)]


@router.get("/products/{product_id}/reviews", response_model=ReviewPage)
def product_reviews(product_id: uuid.UUID, limit: Limit = 20, cursor: str | None = Query(None, max_length=200)):
    with session_scope() as s:
        return service.product_reviews(s, product_id, limit, cursor)


@router.post("/order-items/{order_item_id}/review", response_model=ReviewOut, status_code=201)
def create_review(order_item_id: uuid.UUID, body: ReviewRequest, response: Response,
                  auth: CurrentAuth = Depends(require_role("buyer"))):
    with session_scope() as s:
        out = service.create(s, auth.user, order_item_id, body)
    response.headers["Location"] = f"/api/v1/reviews/{out.id}"
    return out


@router.patch("/reviews/{review_id}", response_model=ReviewOut)
def edit_review(review_id: uuid.UUID, body: ReviewUpdateRequest, auth: CurrentAuth = Depends(current_auth)):
    with session_scope() as s:
        return service.edit(s, auth.user, review_id, body)


@router.delete("/reviews/{review_id}", status_code=204)
def remove_review(review_id: uuid.UUID, auth: CurrentAuth = Depends(current_auth)):
    with session_scope() as s:
        service.remove(s, auth.user, review_id)
    return Response(status_code=204)


@router.put("/reviews/{review_id}/visibility", response_model=ReviewOut)
def set_visibility(review_id: uuid.UUID, body: ReviewVisibilityRequest,
                   auth: CurrentAuth = Depends(require_role("admin"))):
    with session_scope() as s:
        return service.set_visibility(s, auth.user, review_id, body.status)


@router.get("/users/me/reviews", response_model=ReviewPage)
def my_reviews(limit: Limit = 20, cursor: str | None = Query(None, max_length=200),
               auth: CurrentAuth = Depends(current_auth)):
    with session_scope() as s:
        return service.my_reviews(s, auth.user.id, limit, cursor)
