"""Đánh giá sau mua (REQ-19/20/21, SPEC-19..21).

- Chỉ người mua của dòng hàng, khi đơn đã `completed`, được gửi đúng một đánh giá (UNIQUE order_item_id,
  khóa dòng hàng để hai request đồng thời không cùng qua).
- Tác giả sửa được nội dung/điểm; "gỡ" chuyển sang `hidden` nên dòng hàng không được đánh giá lại.
- Admin ẩn/hiện lại. Chỉ review `visible` được hiển thị công khai và tính vào điểm sản phẩm.
"""
import base64
import logging
import uuid
from datetime import datetime

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from accounts.model import Role, User
from catalog.model import Product
from common.errors import ProblemError
from orders.model import Order, OrderItem, OrderStatus
from reviews.model import Review, ReviewStatus
from reviews.schema import ReviewAuthor, ReviewOut, ReviewPage, ReviewRequest, ReviewUpdateRequest

log = logging.getLogger("app")


def _encode(review: Review) -> str:
    return base64.urlsafe_b64encode(f"{review.created_at.isoformat()}|{review.id}".encode()).decode()


def _decode(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        ts, rid = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        return datetime.fromisoformat(ts), uuid.UUID(rid)
    except (ValueError, UnicodeDecodeError):
        raise ProblemError(400, "invalid-cursor", "Cursor không hợp lệ.")


def _out(review: Review, author_name: str) -> ReviewOut:
    return ReviewOut(
        id=review.id, product_id=review.product_id, order_item_id=review.order_item_id,
        author=ReviewAuthor(full_name=author_name), rating=review.rating, content=review.content,
        status=review.status, created_at=review.created_at, updated_at=review.updated_at,
    )


def recompute_rating(s: Session, product_id: uuid.UUID) -> None:
    avg, count = s.execute(
        select(func.coalesce(func.avg(Review.rating), 0), func.count())
        .where(Review.product_id == product_id, Review.status == ReviewStatus.VISIBLE.value)
    ).one()
    s.execute(update(Product).where(Product.id == product_id)
              .values(rating_avg=round(float(avg), 2), rating_count=count))


def _page(s: Session, stmt, limit: int, cursor: str | None) -> ReviewPage:
    if cursor:
        ts, rid = _decode(cursor)
        stmt = stmt.where(tuple_(Review.created_at, Review.id) < tuple_(ts, rid))
    rows = s.execute(stmt.order_by(Review.created_at.desc(), Review.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return ReviewPage(items=[_out(r, name) for r, name in page],
                      next_cursor=_encode(page[-1][0]) if len(rows) > limit else None)


def product_reviews(s: Session, product_id: uuid.UUID, limit: int, cursor: str | None) -> ReviewPage:
    if s.get(Product, product_id) is None:
        raise ProblemError(404, "product-not-found", "Không tìm thấy sản phẩm.")
    stmt = (select(Review, User.full_name).join(User, User.id == Review.user_id)
            .where(Review.product_id == product_id, Review.status == ReviewStatus.VISIBLE.value))
    return _page(s, stmt, limit, cursor)


def my_reviews(s: Session, user_id: uuid.UUID, limit: int, cursor: str | None) -> ReviewPage:
    stmt = select(Review, User.full_name).join(User, User.id == Review.user_id).where(Review.user_id == user_id)
    return _page(s, stmt, limit, cursor)


def create(s: Session, user: User, order_item_id: uuid.UUID, body: ReviewRequest) -> ReviewOut:
    row = s.execute(
        select(OrderItem, Order.buyer_id, Order.status).join(Order, Order.id == OrderItem.order_id)
        .where(OrderItem.id == order_item_id).with_for_update(of=OrderItem)
    ).first()
    if row is None:
        raise ProblemError(404, "order-item-not-found", "Không tìm thấy dòng hàng.")
    item, buyer_id, status = row
    if buyer_id != user.id:
        raise ProblemError(403, "forbidden", "Bạn chỉ đánh giá được sản phẩm mình đã mua.")
    if status != OrderStatus.COMPLETED.value:
        raise ProblemError(409, "order-not-completed", "Chỉ đánh giá được khi đơn đã hoàn tất.")
    if s.scalar(select(Review.id).where(Review.order_item_id == item.id)) is not None:
        raise ProblemError(409, "already-reviewed", "Dòng hàng này đã được đánh giá.")
    review = Review(order_item_id=item.id, product_id=item.product_id, user_id=user.id,
                    rating=body.rating, content=(body.content or "").strip() or None)
    s.add(review)
    try:
        with s.begin_nested():
            s.flush()
    except IntegrityError:
        raise ProblemError(409, "already-reviewed", "Dòng hàng này đã được đánh giá.")
    recompute_rating(s, item.product_id)
    s.refresh(review)
    return _out(review, user.full_name)


def _get(s: Session, review_id: uuid.UUID) -> Review:
    review = s.scalar(select(Review).where(Review.id == review_id).with_for_update())
    if review is None:
        raise ProblemError(404, "review-not-found", "Không tìm thấy đánh giá.")
    return review


def _author_name(s: Session, review: Review) -> str:
    return s.scalar(select(User.full_name).where(User.id == review.user_id))


def edit(s: Session, user: User, review_id: uuid.UUID, body: ReviewUpdateRequest) -> ReviewOut:
    review = _get(s, review_id)
    if review.user_id != user.id:
        raise ProblemError(403, "forbidden", "Chỉ tác giả được sửa đánh giá.")
    if review.status != ReviewStatus.VISIBLE.value:
        raise ProblemError(404, "review-not-found", "Đánh giá đã được gỡ.")
    if "rating" in body.model_fields_set:
        review.rating = body.rating
    if "content" in body.model_fields_set:
        review.content = (body.content or "").strip() or None
    s.flush()
    recompute_rating(s, review.product_id)
    s.refresh(review)
    return _out(review, user.full_name)


def remove(s: Session, user: User, review_id: uuid.UUID) -> None:
    review = _get(s, review_id)
    if review.user_id != user.id and user.role != Role.ADMIN.value:
        raise ProblemError(403, "forbidden", "Chỉ tác giả hoặc quản trị viên được gỡ đánh giá.")
    review.status = ReviewStatus.HIDDEN.value
    s.flush()
    recompute_rating(s, review.product_id)
    log.info("review_removed actor=%s review_id=%s", user.id, review.id)


def set_visibility(s: Session, actor: User, review_id: uuid.UUID, status: str) -> ReviewOut:
    review = _get(s, review_id)
    review.status = status
    s.flush()
    recompute_rating(s, review.product_id)
    s.refresh(review)
    log.info("review_visibility actor=%s review_id=%s status=%s", actor.id, review.id, status)
    return _out(review, _author_name(s, review))
