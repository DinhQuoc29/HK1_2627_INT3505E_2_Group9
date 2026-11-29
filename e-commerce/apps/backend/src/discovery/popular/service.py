"""Đọc danh sách Phổ biến đã tính sẵn (SPEC-08) và áp một bộ lọc chung lúc trả (SPEC-09).

Không phụ thuộc model: đọc product_popularity + catalog, nên dùng được làm fallback khi model lỗi/quá hạn.
Không đọc lịch sử của người dùng, nên người tắt cá nhân hóa vẫn nhận đúng danh sách này (SPEC-10).

Bộ lọc (eligible): sản phẩm đang bán, còn hàng, giá <= ngân sách (nếu có), đúng danh mục (nếu có).
Thứ tự: điểm giảm dần; sản phẩm chưa có điểm (chưa ai tương tác, hoặc job chưa chạy) vẫn được xếp sau
theo số đánh giá rồi độ mới, nên danh sách không bao giờ rỗng khi catalog còn hàng.
Mỗi shop tối đa `shop_cap` sản phẩm ở phần đầu; thiếu hàng thì phần vượt cap mới được thêm vào cuối.
"""
import math
import random
import time
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import bindparam, select, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Session, contains_eager

from catalog.model import Product, ProductImage, Shop
from catalog.schema import CatalogProductCard
from db import new_id
from orders.model import Inventory

MAX_LIMIT = 50
NEW_USER_CATEGORIES = 10
FALLBACK_REASONS = ("cold_start", "personalization_off", "guest", "model_error", "timeout", "stale_model")


def default_shop_cap(limit: int) -> int:
    return max(2, math.ceil(limit / 5))


@dataclass
class Ranked:
    product_id: uuid.UUID
    shop_id: uuid.UUID
    category_id: uuid.UUID
    price: int
    score: float


_RANKED_SQL = text("""
    WITH eligible AS (
        SELECT p.id, p.shop_id, p.category_id, p.price, COALESCE(pp.score, 0) AS score,
               p.rating_count, p.created_at,
               row_number() OVER (PARTITION BY p.shop_id
                                  ORDER BY COALESCE(pp.score, 0) DESC, p.rating_count DESC, p.created_at DESC, p.id)
                   AS shop_rank
          FROM products p
          JOIN inventories i ON i.product_id = p.id AND i.quantity > 0
          JOIN categories c ON c.id = p.category_id
          LEFT JOIN categories parent ON parent.id = c.parent_id
          LEFT JOIN product_popularity pp ON pp.product_id = p.id
         WHERE p.status = 'active'
           AND (CAST(:max_price AS BIGINT) IS NULL OR p.price <= :max_price)
           AND (CAST(:category AS TEXT) IS NULL OR c.slug = :category OR parent.slug = :category)
           AND NOT (p.id = ANY(:exclude))
    )
    SELECT id, shop_id, category_id, price, score
      FROM eligible
     ORDER BY (shop_rank > :cap), score DESC, rating_count DESC, created_at DESC, id
     LIMIT :n
""").bindparams(bindparam("exclude", type_=ARRAY(UUID(as_uuid=True))))


def ranked(s: Session, n: int, *, max_price: int | None = None, category: str | None = None,
           exclude: list[uuid.UUID] | tuple = (), shop_cap: int | None = None) -> list[Ranked]:
    """Danh sách Phổ biến đã lọc, chỉ id + điểm (dùng làm fallback cho module gợi ý khác)."""
    rows = s.execute(_RANKED_SQL, {
        "max_price": max_price, "category": category, "exclude": list(exclude),
        "cap": shop_cap if shop_cap is not None else default_shop_cap(n), "n": n,
    }).all()
    return [Ranked(*row) for row in rows]


def computed_at(s: Session) -> datetime | None:
    return s.scalar(text("SELECT max(computed_at) FROM product_popularity"))


def cards(s: Session, picked: list[Ranked]) -> list[tuple[CatalogProductCard, float]]:
    """Dữ liệu hiển thị (giống thẻ sản phẩm ở trang danh sách) theo đúng thứ tự `picked`."""
    if not picked:
        return []
    cover = (
        select(ProductImage.url).where(ProductImage.product_id == Product.id)
        .order_by(ProductImage.position).limit(1).scalar_subquery()
    )
    rows = s.execute(
        select(Product, Inventory.quantity, cover)
        .join(Product.shop).join(Shop.province)
        .options(contains_eager(Product.shop).contains_eager(Shop.province))
        .join(Inventory, Inventory.product_id == Product.id)
        .where(Product.id.in_([r.product_id for r in picked]))
    ).all()
    by_id = {product.id: (product, quantity, image) for product, quantity, image in rows}
    out = []
    for r in picked:
        if r.product_id not in by_id:       # vừa bị ẩn/xóa giữa hai câu truy vấn
            continue
        product, quantity, image = by_id[r.product_id]
        out.append((CatalogProductCard(
            id=product.id, name=product.name, brand=product.brand, price=product.price,
            in_stock=quantity > 0, shop=product.shop, image_url=image,
        ), r.score))
    return out


def popular(s: Session, limit: int, *, max_price: int | None = None, category: str | None = None,
            exclude: list[uuid.UUID] | tuple = ()) -> list[Ranked]:
    return ranked(s, limit, max_price=max_price, category=category, exclude=exclude)


def new_user_mix(s: Session, limit: int, *, max_price: int | None = None, seed: str | None = None,
                 categories: int = NEW_USER_CATEGORIES) -> list[Ranked]:
    """Người mới: chọn ngẫu nhiên `categories` danh mục cấp 2 còn hàng, lấy luân phiên món phổ biến nhất
    của từng danh mục để trang đầu đa dạng thay vì toàn hàng của một ngành đang hot.
    `seed` cố định (vd. id người dùng + ngày) thì cùng người thấy cùng danh sách trong ngày."""
    pool = ranked(s, max(limit * 25, 300), max_price=max_price, shop_cap=limit)
    by_category: dict[uuid.UUID, list[Ranked]] = {}
    for r in pool:
        by_category.setdefault(r.category_id, []).append(r)
    rng = random.Random(seed)
    chosen = sorted(by_category, key=str)
    chosen = rng.sample(chosen, min(categories, len(chosen)))
    queues = [by_category[c] for c in chosen]
    cap, per_shop, out = default_shop_cap(limit), {}, []
    while len(out) < limit and any(queues):
        for q in queues:
            while q:
                r = q.pop(0)
                if per_shop.get(r.shop_id, 0) < cap:
                    per_shop[r.shop_id] = per_shop.get(r.shop_id, 0) + 1
                    out.append(r)
                    break
            if len(out) == limit:
                break
    if len(out) < limit:                    # ít danh mục quá: bù bằng danh sách phổ biến chung
        taken = {r.product_id for r in out}
        out += [r for r in pool if r.product_id not in taken][: limit - len(out)]
    return out


def log_request(s: Session, *, placement: str, items: list[tuple[CatalogProductCard, float]], requested: int,
                started: float, user_id: uuid.UUID | None, session_id: uuid.UUID | None,
                max_price: int | None, fallback_reason: str | None = None,
                context_product_id: uuid.UUID | None = None, source: str = "popular",
                model_version: str | None = None) -> uuid.UUID:
    """Ghi recommendation_requests/items (EVT-2, Q04, Q05). Trả id để FE gắn vào impression/click."""
    request_id = new_id()
    s.execute(text("""
        INSERT INTO recommendation_requests (id, user_id, session_id, placement, context_product_id, max_price,
                                             source, fallback_reason, model_version, requested_count,
                                             returned_count, latency_ms)
        VALUES (:id, :user_id, :session_id, :placement, :context, :max_price, :source, :reason, :model_version,
                :requested, :returned, :latency)
    """), {"id": request_id, "user_id": user_id, "session_id": session_id, "placement": placement,
           "context": context_product_id, "max_price": max_price, "reason": fallback_reason,
           "source": source, "model_version": model_version,
           "requested": requested, "returned": len(items),
           "latency": int((time.perf_counter() - started) * 1000)})
    if items:
        s.execute(text("""
            INSERT INTO recommendation_items (request_id, rank, product_id, score, price_at_time)
            VALUES (:request_id, :rank, :product_id, :score, :price)
        """), [{"request_id": request_id, "rank": i, "product_id": card.id, "score": score, "price": card.price}
               for i, (card, score) in enumerate(items, start=1)])
    return request_id
