"""Gợi ý trang chủ (cá nhân hóa) và sản phẩm tương tự (SPEC-08), luôn qua bộ lọc chung (SPEC-09).

Trang chủ — thứ tự ưu tiên nguồn:
  1. Kết quả model tính sẵn trong user_recommendations (pipeline ML offline ghi vào), nếu còn mới.
  2. Model nội dung "content-v1": hồ sơ sở thích từ behavior_events 90 ngày (xem, click, giỏ, mua; trọng số
     giảm dần theo thời gian) -> điểm = mức hợp danh mục + thương hiệu + độ phổ biến + độ hợp giá.
  3. Danh sách Phổ biến (fallback) với lý do: guest, personalization_off, cold_start, timeout, model_error.
Người tắt cá nhân hóa (SPEC-10): không đọc lịch sử, không dùng danh sách cá nhân tính sẵn.

Sản phẩm tương tự: dùng product_similarities nếu có, không thì xếp theo thuộc tính chung (cùng danh mục,
cùng thương hiệu, tên gần giống, giá gần) rồi độ phổ biến; luôn loại chính sản phẩm đang xem.
"""
from __future__ import annotations

import logging
import math
import re
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from accounts.preferences import personalization_enabled
from common.errors import ProblemError
from discovery.popular import service as popular
from discovery.popular.service import Ranked
from discovery.recommendations.eligibility import keep_eligible

log = logging.getLogger("app")

CONTENT_MODEL = "content-v1"
SIMILAR_MODEL = "attributes-v1"
HISTORY_DAYS = 90
HALF_LIFE_DAYS = 14
PRECOMPUTED_MAX_AGE_DAYS = 7
EVENT_WEIGHTS = {"product_view": 1.0, "click": 0.5, "view_review": 1.0, "add_to_cart": 3.0, "purchase": 5.0}
_TOKEN = re.compile(r"[a-z0-9]+")


class RecommendationTimeout(Exception):
    pass


@dataclass
class Result:
    items: list[Ranked]
    source: str                 # model | popular
    fallback_reason: str | None
    model_version: str | None


# ---------------------------------------------------------------------------------------------------
# Trang chủ
# ---------------------------------------------------------------------------------------------------
_PROFILE_SQL = text("""
    SELECT e.event_type, EXTRACT(EPOCH FROM (now() - e.occurred_at)) / 86400.0 AS age_days,
           e.product_id, p.category_id, p.brand, p.price
      FROM behavior_events e
      JOIN products p ON p.id = e.product_id
     WHERE e.user_id = :user_id
       AND e.occurred_at >= now() - make_interval(days => :days)
       AND e.event_type IN ('product_view', 'click', 'view_review', 'add_to_cart', 'purchase')
     ORDER BY e.occurred_at DESC
     LIMIT 500
""")

_CANDIDATES_SQL = text("""
    WITH c AS (
        SELECT p.id, p.shop_id, p.category_id, p.price, p.brand, COALESCE(pp.score, 0) AS pop,
               row_number() OVER (PARTITION BY p.category_id ORDER BY COALESCE(pp.score, 0) DESC, p.id) AS rn
          FROM products p
          JOIN inventories i ON i.product_id = p.id AND i.quantity > 0
          LEFT JOIN product_popularity pp ON pp.product_id = p.id
         WHERE p.status = 'active'
           AND p.category_id = ANY(:categories)
           AND (CAST(:max_price AS BIGINT) IS NULL OR p.price <= :max_price)
           AND NOT (p.id = ANY(:exclude))
    )
    SELECT id, shop_id, category_id, price, brand, pop FROM c WHERE rn <= :per_category
""").bindparams(bindparam("categories", type_=ARRAY(UUID(as_uuid=True))),
                bindparam("exclude", type_=ARRAY(UUID(as_uuid=True))))

_PRECOMPUTED_SQL = text("""
    SELECT ur.product_id, p.shop_id, p.category_id, p.price, ur.score, ur.model_version
      FROM user_recommendations ur
      JOIN products p ON p.id = ur.product_id
     WHERE ur.user_id = :user_id AND ur.generated_at >= now() - make_interval(days => :days)
     ORDER BY ur.rank
""")


@dataclass
class Profile:
    categories: dict[uuid.UUID, float]
    brands: dict[str, float]
    log_price: float | None
    purchased: set[uuid.UUID]


def build_profile(s: Session, user_id: uuid.UUID) -> Profile | None:
    rows = s.execute(_PROFILE_SQL, {"user_id": user_id, "days": HISTORY_DAYS}).all()
    if not rows:
        return None
    categories: dict[uuid.UUID, float] = defaultdict(float)
    brands: dict[str, float] = defaultdict(float)
    price_sum = weight_sum = 0.0
    purchased = set()
    for event_type, age_days, product_id, category_id, brand, price in rows:
        w = EVENT_WEIGHTS[event_type] * 0.5 ** (float(age_days) / HALF_LIFE_DAYS)
        categories[category_id] += w
        if brand:
            brands[brand.lower()] += w
        price_sum += w * math.log(price)
        weight_sum += w
        if event_type == "purchase":
            purchased.add(product_id)
    return Profile(dict(categories), dict(brands), price_sum / weight_sum if weight_sum else None, purchased)


def _with_timeout(s: Session, timeout_ms: int, fn):
    """Chạy fn trong savepoint với statement_timeout của Postgres; vượt ngưỡng thì RecommendationTimeout."""
    started = time.perf_counter()
    try:
        with s.begin_nested():
            s.execute(text("SELECT set_config('statement_timeout', :v, true)"), {"v": str(max(1, timeout_ms))})
            result = fn()
            s.execute(text("SELECT set_config('statement_timeout', '0', true)"))
    except DBAPIError as exc:
        if "statement timeout" in str(exc.orig).lower() or "canceling statement" in str(exc.orig).lower():
            raise RecommendationTimeout() from exc
        raise
    if (time.perf_counter() - started) * 1000 > timeout_ms:
        raise RecommendationTimeout()
    return result


def _diversify(scored: list[Ranked], limit: int) -> list[Ranked]:
    shop_cap = popular.default_shop_cap(limit)
    category_cap = max(2, math.ceil(limit * 0.4))
    per_shop: dict = defaultdict(int)
    per_category: dict = defaultdict(int)
    out, rest = [], []
    for r in scored:
        if per_shop[r.shop_id] < shop_cap and per_category[r.category_id] < category_cap:
            per_shop[r.shop_id] += 1
            per_category[r.category_id] += 1
            out.append(r)
        else:
            rest.append(r)
        if len(out) == limit:
            return out
    return out + rest[: limit - len(out)]


def content_ranking(s: Session, profile: Profile, limit: int, max_price: int | None) -> list[Ranked]:
    top_categories = sorted(profile.categories, key=profile.categories.get, reverse=True)[:6]
    rows = s.execute(_CANDIDATES_SQL, {
        "categories": top_categories, "max_price": max_price, "exclude": list(profile.purchased),
        "per_category": max(limit * 3, 60),
    }).all()
    if not rows:
        return []
    max_cat = max(profile.categories[c] for c in top_categories)
    max_brand = max(profile.brands.values(), default=0.0)
    max_pop = max((row.pop for row in rows), default=0.0) or 1.0
    scored = []
    for row in rows:
        cat = profile.categories.get(row.category_id, 0.0) / max_cat
        brand = profile.brands.get((row.brand or "").lower(), 0.0) / max_brand if max_brand else 0.0
        pop = row.pop / max_pop
        fit = 0.0
        if profile.log_price is not None:
            fit = max(0.0, 1.0 - abs(math.log(row.price) - profile.log_price) / math.log(4))
        score = 0.5 * cat + 0.15 * brand + 0.25 * pop + 0.1 * fit
        scored.append(Ranked(row.id, row.shop_id, row.category_id, row.price, score))
    scored.sort(key=lambda r: (-r.score, str(r.product_id)))
    return _diversify(scored, limit)


def precomputed_ranking(s: Session, user_id: uuid.UUID) -> tuple[list[Ranked], str | None]:
    rows = s.execute(_PRECOMPUTED_SQL, {"user_id": user_id, "days": PRECOMPUTED_MAX_AGE_DAYS}).all()
    return [Ranked(r[0], r[1], r[2], r[3], float(r[4])) for r in rows], (rows[0][5] if rows else None)


def _fill(s: Session, items: list[Ranked], limit: int, max_price: int | None, exclude: set) -> list[Ranked]:
    if len(items) >= limit:
        return items[:limit]
    taken = {r.product_id for r in items} | exclude
    extra = popular.ranked(s, limit - len(items) + len(taken), max_price=max_price, exclude=list(taken))
    return items + [r for r in extra if r.product_id not in taken][: limit - len(items)]


def _popular_result(s: Session, limit: int, max_price: int | None, reason: str) -> Result:
    return Result(popular.ranked(s, limit, max_price=max_price), "popular", reason, None)


def home(s: Session, user_id: uuid.UUID | None, limit: int, max_price: int | None, timeout_ms: int) -> Result:
    if user_id is None:
        result = _popular_result(s, limit, max_price, "guest")
    elif not personalization_enabled(s, user_id):
        result = _popular_result(s, limit, max_price, "personalization_off")
    else:
        try:
            result = _with_timeout(s, timeout_ms, lambda: _personalized(s, user_id, limit, max_price))
        except RecommendationTimeout:
            log.warning("recommendation_timeout user=%s", user_id)
            result = _popular_result(s, limit, max_price, "timeout")
        except ProblemError:
            raise
        except Exception:
            log.exception("recommendation_model_error")
            result = _popular_result(s, limit, max_price, "model_error")
    result.items = keep_eligible(s, result.items, max_price)
    return result


def _personalized(s: Session, user_id: uuid.UUID, limit: int, max_price: int | None) -> Result:
    items, version = precomputed_ranking(s, user_id)
    items = keep_eligible(s, items, max_price)
    profile = build_profile(s, user_id)
    purchased = profile.purchased if profile else set()
    if items:
        return Result(_fill(s, items, limit, max_price, purchased), "model", None, version)
    if profile is None:
        return _popular_result(s, limit, max_price, "cold_start")
    ranked = content_ranking(s, profile, limit, max_price)
    if not ranked:
        return _popular_result(s, limit, max_price, "cold_start")
    return Result(_fill(s, ranked, limit, max_price, purchased), "model", None, CONTENT_MODEL)


# ---------------------------------------------------------------------------------------------------
# Sản phẩm tương tự
# ---------------------------------------------------------------------------------------------------
_CONTEXT_SQL = text("""
    SELECT p.id, p.category_id, c.parent_id, p.brand, p.price, p.name_normalized
      FROM products p JOIN categories c ON c.id = p.category_id
     WHERE p.id = :id
""")

_SIMILAR_CANDIDATES_SQL = text("""
    SELECT p.id, p.shop_id, p.category_id, p.price, p.brand, p.name_normalized, COALESCE(pp.score, 0) AS pop
      FROM products p
      JOIN categories c ON c.id = p.category_id
      JOIN inventories i ON i.product_id = p.id AND i.quantity > 0
      LEFT JOIN product_popularity pp ON pp.product_id = p.id
     WHERE p.status = 'active' AND p.id <> :id
       AND (c.id = :category_id OR c.parent_id = :parent_id)
       AND (CAST(:max_price AS BIGINT) IS NULL OR p.price <= :max_price)
     ORDER BY (c.id = :category_id) DESC, COALESCE(pp.score, 0) DESC
     LIMIT 600
""")

_PRECOMPUTED_SIMILAR_SQL = text("""
    SELECT ps.similar_product_id, p.shop_id, p.category_id, p.price, ps.score, ps.model_version
      FROM product_similarities ps JOIN products p ON p.id = ps.similar_product_id
     WHERE ps.product_id = :id
     ORDER BY ps.rank
""")


def _tokens(name: str) -> set[str]:
    return {t for t in _TOKEN.findall(name or "") if len(t) > 1}


def similar(s: Session, product_id: uuid.UUID, limit: int, max_price: int | None) -> Result:
    ctx = s.execute(_CONTEXT_SQL, {"id": product_id}).first()
    if ctx is None:
        raise ProblemError(404, "product-not-found", "Không tìm thấy sản phẩm.")
    rows = s.execute(_PRECOMPUTED_SIMILAR_SQL, {"id": product_id}).all()
    if rows:
        items = keep_eligible(s, [Ranked(r[0], r[1], r[2], r[3], float(r[4])) for r in rows], max_price)
        if items:
            return Result(items[:limit], "model", None, rows[0][5])
    try:
        candidates = s.execute(_SIMILAR_CANDIDATES_SQL, {
            "id": product_id, "category_id": ctx.category_id, "parent_id": ctx.parent_id, "max_price": max_price,
        }).all()
    except Exception:
        log.exception("similar_model_error")
        result = _popular_result(s, limit, max_price, "model_error")
        result.items = keep_eligible(s, [r for r in result.items if r.product_id != product_id], max_price)
        return result
    base_tokens = _tokens(ctx.name_normalized)
    brand = (ctx.brand or "").lower()
    max_pop = max((c.pop for c in candidates), default=0.0) or 1.0
    scored = []
    for c in candidates:
        tokens = _tokens(c.name_normalized)
        jaccard = len(tokens & base_tokens) / len(tokens | base_tokens) if tokens | base_tokens else 0.0
        price_fit = max(0.0, 1.0 - abs(math.log(c.price) - math.log(ctx.price)) / math.log(4))
        score = (
            0.3 * (c.category_id == ctx.category_id) + 0.2 * (bool(brand) and (c.brand or "").lower() == brand)
            + 0.3 * jaccard + 0.1 * price_fit + 0.1 * (c.pop / max_pop)
        )
        scored.append(Ranked(c.id, c.shop_id, c.category_id, c.price, score))
    scored.sort(key=lambda r: (-r.score, str(r.product_id)))
    items = keep_eligible(s, scored[: limit * 2], max_price)[:limit]
    if not items:
        result = _popular_result(s, limit + 1, max_price, "cold_start")
        result.items = keep_eligible(s, [r for r in result.items if r.product_id != product_id], max_price)[:limit]
        return result
    return Result(items, "model", None, SIMILAR_MODEL)
