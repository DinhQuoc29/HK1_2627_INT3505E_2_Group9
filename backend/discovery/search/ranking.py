from collections import defaultdict
from backend.commerce.catalog.schemas import CategorySummary

from .bm25 import CANDIDATE_LIMIT, normalize_lexical_text, query_sparse_vector, tokenize
from .embeddings import BoundedQueryEncoder
from .qdrant import QdrantStore, point_text
from .rerank import RERANK_DEPTH, BoundedReranker
from .schemas import CATEGORY_PREVIEW_LIMIT, PRODUCT_PREVIEW_LIMIT

RRF_CONSTANT = 60
PREVIEW_CANDIDATE_LIMIT = 20
PREVIEW_SEMANTIC_TIMEOUT = 0.120


def starts_with(words: tuple[str, ...], prefix: tuple[str, ...], *, strict: bool = False) -> bool:
    length = len(prefix)
    return (
        len(words) >= length
        and words[:length - 1] == prefix[:-1]
        and words[length - 1].startswith(prefix[-1])
        and (not strict or words[length - 1] != prefix[-1])
    )


def category_previews(query: str, categories: list[CategorySummary]) -> list[CategorySummary]:
    prefix = tuple(tokenize(query))
    if not prefix:
        return []
    normalized_query = normalize_lexical_text(query)
    matches = []
    for category in categories:
        normalized_name = normalize_lexical_text(category.name)
        words = tuple(tokenize(category.name))
        if normalized_name == normalized_query:
            priority = 0
        elif starts_with(words, prefix):
            priority = 1
        elif any(starts_with(words[start:], prefix) for start in range(1, len(words))):
            priority = 2
        else:
            continue
        matches.append((priority, normalized_name, category.slug, category))
    matches.sort(key=lambda match: match[:3])
    return [category for _, _, _, category in matches[:CATEGORY_PREVIEW_LIMIT]]


def rerank_text(title: str, category: str | None) -> str:
    """What the cross-encoder reads for a product: the title, then its category (which names the audience)."""
    return f"{title}. Category: {category}" if category else title


def reciprocal_rank_fusion(*rankings: list[int], weights: tuple[float, ...] | None = None) -> list[int]:
    scores: dict[int, float] = defaultdict(float)
    if weights is None:
        weights = (1.0,) * len(rankings)
    for ranking, weight in zip(rankings, weights, strict=True):
        for position, product_id in enumerate(dict.fromkeys(ranking), 1):
            scores[product_id] += weight / (RRF_CONSTANT + position)
    return sorted(scores, key=lambda product_id: (-scores[product_id], product_id))


# Qdrant's native RRF returns at most this many fused products; the API pages through them (offset is capped at 400).
FUSED_LIMIT = 2 * CANDIDATE_LIMIT
TITLE_SCAN_LIMIT = 100


class SearchEngine:
    """Hybrid ranking over Qdrant. Eligibility is a filter inside every retrieval branch; None means all active."""

    def __init__(self, store: QdrantStore) -> None:
        self.store = store

    def rank(self, query: str, eligible_ids: set[int] | None, encoder: BoundedQueryEncoder | None = None,
             reranker: BoundedReranker | None = None) -> list[int]:
        sparse = query_sparse_vector(query)
        if sparse is None:
            return []
        query_vector = encoder.embed(query) if encoder is not None else None
        if query_vector is None:
            points = self.store.lexical_points(sparse, eligible_ids, CANDIDATE_LIMIT)
        else:
            points = self.store.hybrid_points(sparse, query_vector, eligible_ids, FUSED_LIMIT, CANDIDATE_LIMIT)
        ranked = [int(point["id"]) for point in points]
        if reranker is None:
            return ranked
        # Only the head is reranked: it is what a shopper sees, and the cross-encoder cost grows per listing.
        head = [(int(point["id"]), text) for point in points[:RERANK_DEPTH] if (text := point_text(point))]
        if len(head) < 2:
            return ranked
        order = reranker.rerank(query, [(product_id, rerank_text(*text)) for product_id, text in head])
        if order is None:
            return ranked
        reranked = set(order)
        return order + [product_id for product_id in ranked if product_id not in reranked]

    def preview_rank(
        self, query: str, eligible_ids: set[int] | None, encoder: BoundedQueryEncoder | None = None,
    ) -> list[int]:
        prefix = tuple(tokenize(query))
        if len(query) < 2 or not prefix:
            return []
        # Until popularity scores are produced, title-prefix ties use product ID.
        candidates = self.store.title_matches(" ".join(prefix), eligible_ids, TITLE_SCAN_LIMIT)
        title_words = {product_id: tuple(tokenize(title)) for product_id, title in candidates}
        matching_titles = [
            product_id for product_id, words in title_words.items()
            if any(starts_with(words[start:], prefix) for start in range(len(words)))
        ]
        if len(query) == 2:
            return matching_titles[:PREVIEW_CANDIDATE_LIMIT]

        title_rank = matching_titles[:PREVIEW_CANDIDATE_LIMIT]
        sparse = query_sparse_vector(query)
        lexical = self.store.lexical(sparse, eligible_ids, PREVIEW_CANDIDATE_LIMIT) if sparse else []
        semantic = []
        if encoder is not None:
            vector = encoder.embed(query, timeout=PREVIEW_SEMANTIC_TIMEOUT)
            if vector is not None:
                semantic = self.store.semantic(vector, eligible_ids, PREVIEW_CANDIDATE_LIMIT)

        ranked = reciprocal_rank_fusion(title_rank, lexical, semantic)
        for product_id in title_rank:
            words = title_words[product_id]
            if any(starts_with(words[start:], prefix, strict=True) for start in range(len(words))):
                if product_id not in ranked[:PRODUCT_PREVIEW_LIMIT]:
                    ranked.remove(product_id)
                    ranked.insert(PRODUCT_PREVIEW_LIMIT - 1, product_id)
                break
        return ranked
