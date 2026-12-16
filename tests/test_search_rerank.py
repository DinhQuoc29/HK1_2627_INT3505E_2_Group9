from threading import Event

import numpy as np

from backend.discovery.search.bm25 import document_sparse_vector, tokenize
from backend.discovery.search.ranking import SearchEngine, rerank_text
from backend.discovery.search.rerank import BoundedReranker, rerank_order

from search_helpers import axis


def seed(store, rows):
    """rows: (product_id, title, category). Every product matches the keyword 'laptop'."""
    store.upsert([{
        "id": product_id, "vector": {"bm25": document_sparse_vector(f"laptop {title}"), "dense": axis(0).tolist()},
        "payload": {"product_id": product_id, "doc_hash": "", "title": title, "category": category,
                    "title_norm": " ".join(tokenize(title))},
    } for product_id, title, category in rows])


class KeywordScorer:
    """Scores a listing by whether its text contains the word 'Lenovo'."""

    def __init__(self):
        self.calls = []

    def score(self, query, texts):
        self.calls.append((query, texts))
        return np.asarray([1.0 if "Lenovo" in text else 0.0 for text in texts], dtype=np.float32)


def ready(scorer, **options):
    reranker = BoundedReranker(lambda: scorer, **options)
    reranker.warm()
    while reranker._loading is None or not reranker._loading.done():
        pass
    return reranker


def test_rerank_order_breaks_ties_by_incoming_order():
    assert rerank_order(np.asarray([0.5, 2.0, 0.5, 2.0]), [10, 11, 12, 13]) == [11, 13, 10, 12]
    assert rerank_text("Laptop Stand", "Computers") == "Laptop Stand. Category: Computers"
    assert rerank_text("Laptop Stand", None) == "Laptop Stand"


def test_reranker_moves_the_product_above_its_accessories(qdrant_store):
    seed(qdrant_store, [(1, "Laptop Stand", "Computers"), (2, "Laptop Cooling Pad", "Computers"),
                        (3, "Lenovo IdeaPad", "Computers")])
    engine = SearchEngine(qdrant_store)
    hybrid = engine.rank("laptop", None)
    assert hybrid[-1] == 3
    scorer = KeywordScorer()
    reranker = ready(scorer, timeout=2)
    try:
        reranked = engine.rank("laptop", None, reranker=reranker)
        assert reranked[0] == 3 and sorted(reranked) == [1, 2, 3]
        # Ties keep the hybrid order.
        assert reranked[1:] == [item for item in hybrid if item != 3]
        query, texts = scorer.calls[0]
        assert query == "laptop" and "Lenovo IdeaPad. Category: Computers" in texts
        assert engine.rank("laptop", {1, 2}, reranker=reranker) == [item for item in hybrid if item != 3]
        assert reranker.stats()["reranked"] == 2
    finally:
        reranker.close()


def test_slow_or_failing_reranker_keeps_the_hybrid_order(qdrant_store):
    seed(qdrant_store, [(1, "Laptop Stand", "Computers"), (2, "Lenovo IdeaPad", "Computers")])
    engine = SearchEngine(qdrant_store)
    hybrid = engine.rank("laptop", None)
    release = Event()

    class Slow(KeywordScorer):
        def score(self, query, texts):
            release.wait(5)
            return super().score(query, texts)

    slow = ready(Slow(), timeout=0.05)
    try:
        assert engine.rank("laptop", None, reranker=slow) == hybrid
        # While the slow call still runs, the next search does not queue behind it.
        assert engine.rank("laptop", None, reranker=slow) == hybrid
        assert slow.stats()["rerank_fallbacks"] == 2
    finally:
        release.set()
        slow.close()

    def unavailable():
        raise OSError("Model files unavailable")

    failing = BoundedReranker(unavailable, timeout=1)
    try:
        failing.warm()
        assert engine.rank("laptop", None, reranker=failing) == hybrid
    finally:
        failing.close()


def test_points_without_stored_text_are_not_reranked(qdrant_store):
    qdrant_store.upsert([{"id": product_id, "vector": {"bm25": document_sparse_vector("laptop")},
                          "payload": {"product_id": product_id, "doc_hash": ""}} for product_id in (1, 2)])
    scorer = KeywordScorer()
    reranker = ready(scorer, timeout=2)
    try:
        assert SearchEngine(qdrant_store).rank("laptop", None, reranker=reranker) == [1, 2]
        assert scorer.calls == []
    finally:
        reranker.close()
