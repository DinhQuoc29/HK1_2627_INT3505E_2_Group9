"""Rank eligible catalog listings for an interpreted shopping request."""

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Category, Inventory, Product
from backend.commerce.catalog.queries import product_summary, product_summary_query
from backend.discovery.search.routes import request_ranking
from backend.discovery.search.schemas import RankRequest

from .interpreter import SearchIntent
from .schemas import AssistantReply, Suggestion

SUGGESTION_LIMIT = 5


def _eligible_ids(session: Session, cap: int | None) -> list[int]:
    query = (select(Product.id).join(Inventory, Inventory.product_id == Product.id)
             .where(Product.status == "active", Inventory.quantity > 0))
    if cap is not None:
        query = query.where(Product.unit_price <= cap)
    return list(session.scalars(query))


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower()).replace("đ", "d")
    return "".join(char for char in text if unicodedata.category(char) != "Mn")


def _evidence(words: list[str], product: Product, category_name: str) -> tuple[list[str], list[str]]:
    text = _fold(" ".join(filter(None, [product.name, product.brand, category_name, product.description])))
    confirmed = [word for word in words if re.search(rf"\b{re.escape(word)}", text)]
    return confirmed, [word for word in words if word not in confirmed]


def build_reply(session: Session, intent: SearchIntent) -> AssistantReply:
    if intent.action == "clarify":
        assert intent.question is not None
        return AssistantReply(message=intent.question, needs_clarification=True)
    if intent.action == "unsupported":
        return AssistantReply(message="I can help you find one type of product. What would you like to look for?")

    query, cap = intent.query, intent.max_price_vnd
    assert query is not None
    eligible = _eligible_ids(session, cap)
    session.rollback()
    ranked_ids = request_ranking(RankRequest(q=query, eligible_ids=eligible)).product_ids if eligible else []
    ranked_ids = list(dict.fromkeys(ranked_ids))
    words = list(dict.fromkeys(word for word in re.findall(r"[a-z0-9]+", _fold(query)) if len(word) > 2))
    suggestions, missing = _suggestions(session, ranked_ids, cap, words)
    budget = f" at or under {cap:,} VND" if cap is not None else ""
    if suggestions:
        message = f"Here are {len(suggestions)} in-stock listings for “{query}”{budget}."
        if missing:
            message += " None of these listings confirms " + ", ".join(f"“{word}”" for word in sorted(missing)) + "."
    else:
        message = f"I couldn't find an in-stock listing for “{query}”{budget}. Try a broader description or budget."
    return AssistantReply(message=message, query=query, max_price_vnd=str(cap) if cap is not None else None,
                          suggestions=suggestions)


def _suggestions(
    session: Session, ranked_ids: list[int], cap: int | None, words: list[str],
) -> tuple[list[Suggestion], set[str]]:
    suggestions: list[Suggestion] = []
    missing = set(words)
    for start in range(0, len(ranked_ids), 50):
        batch = ranked_ids[start:start + 50]
        statement = (product_summary_query().add_columns(Category.name, Inventory.quantity.label("stock"))
                     .where(Product.id.in_(batch), Product.status == "active", Inventory.quantity > 0))
        if cap is not None:
            statement = statement.where(Product.unit_price <= cap)
        by_id = {row[0].id: row for row in session.execute(statement)}
        for product_id in batch:
            row = by_id.get(product_id)
            if row is None:
                continue
            product, category_slug, shop, quantity, image_url, category_name, stock = row
            confirmed, unconfirmed = _evidence(words, product, category_name)
            # Semantic ranking may include weak candidates even when none of the requested words are present.
            if words and not confirmed:
                continue
            missing.intersection_update(unconfirmed)
            reasons = [
                f"Category: {category_name}." + (f" Brand: {product.brand}." if product.brand else ""),
                f"Price {product.unit_price:,} VND.",
                f"{stock} in stock from {shop.name} ({shop.province_code}).",
            ]
            if confirmed:
                reasons.append("Listing mentions " + ", ".join(f"“{word}”" for word in confirmed) + ".")
            if unconfirmed:
                reasons.append("Not stated in the listing: " + ", ".join(f"“{word}”" for word in unconfirmed) + ".")
            suggestions.append(Suggestion(product=product_summary(product, category_slug, shop, quantity, image_url),
                                          reasons=reasons))
            if len(suggestions) == SUGGESTION_LIMIT:
                return suggestions, missing
    return suggestions, missing
