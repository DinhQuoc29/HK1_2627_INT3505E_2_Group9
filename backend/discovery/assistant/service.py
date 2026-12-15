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
CHILD_AUDIENCE = re.compile(r"\b(?:toddler[s]?|infant[s]?|baby|babies|kids?|children|boys|girls|youth)\b")
MEN_AUDIENCE = re.compile(r"\b(?:men|mens|man)\b")
WOMEN_AUDIENCE = re.compile(r"\b(?:women|womens|woman|ladies)\b")
UNDERWEAR = re.compile(r"\b(?:underwear|panties|boxer shorts|boy shorts|boyshorts)\b")
# Garment nouns that catalog titles use interchangeably, as singular stems.
GARMENT_SYNONYMS = (("trouser", "pant", "slack", "chino"), ("sneaker", "trainer"))
# Listings that never suit a formal occasion, whatever their search score.
CASUAL = re.compile(r"\b(?:hiking|cargo|jogger[s]?|gym|workout|athletic|sweat\w*|running|swim\w*|beach|flip[\W_]?flops?"
                    r"|slippers?|shower|pajamas?|pyjamas?|sleepwear|lounge\w*|tank tops?|hoodies?"
                    r"|cosplay|costumes?|halloween|punk|gothic|steampunk|biker|thigh[\W_]?high|thigh boots?)\b")


def audience_of(titles: list[str]) -> str:
    """Return 'men' or 'women' when every audience word in the titles agrees, otherwise ''."""
    text = _fold(" ".join(titles))
    men, women = MEN_AUDIENCE.search(text), WOMEN_AUDIENCE.search(text)
    return "men" if men and not women else "women" if women and not men else ""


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


def _audience_matches(query: str, title: str) -> bool:
    if CHILD_AUDIENCE.search(query):
        return True
    if CHILD_AUDIENCE.search(title):
        return False
    query_men, query_women = MEN_AUDIENCE.search(query), WOMEN_AUDIENCE.search(query)
    title_men, title_women = MEN_AUDIENCE.search(title), WOMEN_AUDIENCE.search(title)
    return not ((query_men and not query_women and title_women and not title_men)
                or (query_women and not query_men and title_men and not title_women))


def build_reply(session: Session, intent: SearchIntent) -> AssistantReply:
    if intent.action == "clarify":
        assert intent.question is not None
        return AssistantReply(message=intent.question.strip(), needs_clarification=True, outfit_brief=intent.outfit_brief)
    if intent.action == "chat":
        assert intent.reply is not None
        return AssistantReply(message=intent.reply.strip())
    if intent.action == "unsupported":
        return AssistantReply(message="I can help you find one type of product at a time or build an outfit for an "
                                      "occasion. Which would you like to start with?")

    query, cap = intent.query, intent.max_price_vnd
    assert query is not None
    suggestions, missing = rank_suggestions(session, query, cap)
    budget = f" at or under {cap:,} VND" if cap is not None else ""
    if suggestions:
        message = f"Here are {len(suggestions)} in-stock listings for “{query}”{budget}."
        if missing:
            message += " None of these listings confirms " + ", ".join(f"“{word}”" for word in sorted(missing)) + "."
    else:
        message = f"I couldn't find an in-stock listing for “{query}”{budget}. Try a broader description or budget."
    return AssistantReply(message=message, query=query, max_price_vnd=str(cap) if cap is not None else None,
                          suggestions=suggestions)


def rank_suggestions(
    session: Session, query: str, cap: int | None, *, excluded: set[int] | None = None,
    include_affordable: bool = False, product_type: str | None = None, required_feature: str | None = None,
    formal: bool = False, audience: str = "",
) -> tuple[list[Suggestion], set[str]]:
    eligible = _eligible_ids(session, cap)
    if excluded:
        eligible = [product_id for product_id in eligible if product_id not in excluded]
    session.rollback()
    ranked_ids = request_ranking(RankRequest(q=query, eligible_ids=eligible)).product_ids if eligible else []
    ranked_ids = list(dict.fromkeys(ranked_ids))
    if excluded:
        ranked_ids = [product_id for product_id in ranked_ids if product_id not in excluded]
    words = list(dict.fromkeys(word for word in re.findall(r"[a-z0-9]+", _fold(query)) if len(word) > 2))
    title_pattern = None
    if product_type is not None:
        tokens = re.findall(r"[a-z0-9]+", _fold(product_type))
        if not tokens:
            return [], set(words)
        noun = tokens[-1]
        stem = noun[:-1] if noun.endswith("s") and not noun.endswith("ss") else noun
        alternatives = next((group for group in GARMENT_SYNONYMS if stem in group), (stem,))
        last = "(?:" + "|".join([noun, *(f"{word}(?:s|es)?" for word in alternatives)]) + ")"
        title_pattern = re.compile(r"\b" + r"[\W_]+".join([*tokens[:-1], last]) + r"\b")
    feature_tokens = re.findall(r"[a-z0-9]+", _fold(required_feature or ""))
    feature_pattern = re.compile(r"\b" + r"[\W_]+".join(feature_tokens) + r"\b") if feature_tokens else None
    # The audience only guides title filtering; it never becomes a required keyword.
    outfit_query = _fold(f"{query} {audience}".strip())
    excluded_titles = CASUAL if formal and not CASUAL.search(_fold(query)) else None
    if include_affordable:
        coverage: dict[str, int] = {}
        candidates, missing = _suggestions(session, ranked_ids[:50], cap, words, limit=50,
                                           title_pattern=title_pattern, outfit_query=outfit_query, coverage=coverage,
                                           excluded_titles=excluded_titles)
        # Prefer listings that confirm more of the requested words, such as 'chino' or 'dress', over
        # semantic neighbours like gym shorts; the stable sort keeps search order within each tier.
        candidates.sort(key=lambda item: -coverage[item.product.id])
        shortlist = candidates[:SUGGESTION_LIMIT]
        if len(candidates) > SUGGESTION_LIMIT:
            cheapest = min(candidates, key=lambda item: int(item.product.unit_price_vnd))
            if cheapest not in shortlist:
                shortlist[-1] = cheapest
        return shortlist, missing
    return _suggestions(session, ranked_ids, cap, words, title_pattern=title_pattern, outfit_query=outfit_query,
                        feature_pattern=feature_pattern, excluded_titles=excluded_titles)


def _suggestions(
    session: Session, ranked_ids: list[int], cap: int | None, words: list[str],
    *, limit: int = SUGGESTION_LIMIT, title_pattern: re.Pattern | None = None, outfit_query: str = "",
    feature_pattern: re.Pattern | None = None, coverage: dict[str, int] | None = None,
    excluded_titles: re.Pattern | None = None,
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
            if title_pattern is not None:
                title = _fold(product.name)
                if title_pattern.search(title) is None or not _audience_matches(outfit_query, title):
                    continue
                if UNDERWEAR.search(title) and not UNDERWEAR.search(outfit_query):
                    continue
                if excluded_titles is not None and excluded_titles.search(title):
                    continue
            if feature_pattern is not None and feature_pattern.search(
                _fold(" ".join(filter(None, (product.name, product.description))))
            ) is None:
                continue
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
            if coverage is not None:
                coverage[suggestions[-1].product.id] = len(confirmed)
            if len(suggestions) == limit:
                return suggestions, missing
    return suggestions, missing
