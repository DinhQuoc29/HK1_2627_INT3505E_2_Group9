import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from accounts.model import User
from reviews.model import Review, ReviewStatus
from reviews.schema import ProductReviewPreview, ProductReviewSummary


def product_review_summary(s: Session, product_id: uuid.UUID) -> ProductReviewSummary:
    rows = s.execute(
        select(Review, User.full_name, func.count().over().label("total"), func.avg(Review.rating).over().label("average"))
        .join(User, User.id == Review.user_id)
        .where(Review.product_id == product_id, Review.status == ReviewStatus.VISIBLE.value)
        .order_by(Review.created_at.desc(), Review.id.desc())
        .limit(2)
    ).all()
    summary = rows[0] if rows else None
    return ProductReviewSummary(
        average=float(summary.average) if summary is not None else None,
        count=summary.total if summary is not None else 0,
        recent=[
            ProductReviewPreview(id=review.id, author_name=name, rating=review.rating,
                                 content=review.content, created_at=review.created_at)
            for review, name, _, _ in rows
        ],
    )
