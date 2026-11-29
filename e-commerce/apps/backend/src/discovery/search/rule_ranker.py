"""Tìm ứng viên và xếp hạng kết quả catalog theo quy tắc."""
from sqlalchemy import Float, and_, case, column, func, or_, table
from sqlalchemy.dialects.postgresql import UUID

from catalog.model import Category, Product
from catalog.text import normalize_name

# Chỉ đọc hai cột đã có trong migration của bảng thống kê phổ biến.
popularity = table("product_popularity", column("product_id", UUID()), column("score", Float()))


def rank_products(stmt, query: str, parent_category):
    terms = normalize_name(query).split()
    if not terms:
        return stmt.order_by(Product.created_at.desc(), Product.id.desc())

    # brand/description đã chuẩn hóa sẵn trong cột generated (migration 007) — không tính lại cho từng dòng mỗi request.
    attributes = (Product.name_normalized, Product.brand_normalized, Category.name_normalized,
                  parent_category.name_normalized)
    description = Product.description_normalized
    structured_matches = [
        or_(*(attribute.contains(term, autoescape=True) for attribute in attributes))
        for term in terms
    ]
    matches = [
        or_(structured, description.contains(term, autoescape=True))
        for term, structured in zip(terms, structured_matches)
    ]
    name = func.regexp_replace(Product.name_normalized, "[[:space:]]+", " ", "g")
    phrase = " ".join(terms)
    # Bậc: 0 tên trùng khớp, 1 tên chứa nguyên cụm từ, 2 mọi từ có trong tên/thuộc tính, 3 chỉ khớp mô tả.
    relevance = case(
        (name == phrase, 0),
        (name.contains(phrase, autoescape=True), 1),
        (and_(*structured_matches), 2),
        else_=3,
    )
    return (
        stmt.outerjoin(popularity, popularity.c.product_id == Product.id)
        .where(*matches)
        .order_by(relevance, popularity.c.score.desc().nulls_last(), Product.id)
    )
