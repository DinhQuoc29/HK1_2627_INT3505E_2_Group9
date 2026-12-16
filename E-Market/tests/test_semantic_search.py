from threading import Event
from time import sleep

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from backend.discovery.search.bm25 import query_sparse_vector
from backend.discovery.search.backfill import backfill_embeddings, document_text
from backend.discovery.search.embeddings import BoundedQueryEncoder, DIMENSIONS, MODEL_VERSION, input_hash
from backend.discovery.search.index import rebuild_search_index
from backend.discovery.search.models import ProductTextEmbedding, SearchDocument, SearchIndexState
from backend.discovery.search.ranking import SearchEngine, reciprocal_rank_fusion

from search_helpers import axis, dense_ids, seed_points, sync


class FakeEncoder:
    def __init__(self):
        self.batches = []

    def encode(self, texts):
        self.batches.append(texts)
        return np.stack([axis(0) for _ in texts])


def test_fusion_deduplicates_and_resolves_equal_scores_by_product_id():
    assert reciprocal_rank_fusion([9, 2, 9, 5], [2, 9, 7]) == [2, 9, 5, 7]


def test_hybrid_ranks_only_eligible_products_and_embeds_only_the_query(qdrant_store):
    seed_points(qdrant_store, [(1, "wireless headphones", axis(1)), (2, "Bluetooth headset", axis(0)),
                               (3, "wireless headphones", axis(0))])
    snapshot = SearchEngine(qdrant_store)
    fake = FakeEncoder()
    encoder = BoundedQueryEncoder(lambda: fake, timeout=1)
    try:
        encoder.warm().result(timeout=1)
        assert snapshot.rank("wireless headphones", {1, 2}, encoder) == [1, 2]
        assert fake.batches == [["wireless headphones"]]
        assert snapshot.rank("...", {1, 2}, encoder) == []
    finally:
        encoder.close()


def test_missing_vectors_and_encoder_failure_keep_keyword_order(qdrant_store):
    seed_points(qdrant_store, [(1, "hat", axis(0)), (2, "hat hat", axis(1)), (3, "hat", None)])
    snapshot = SearchEngine(qdrant_store)
    keyword = qdrant_store
    attempts = []

    def fail():
        attempts.append(True)
        raise OSError("Model files unavailable")

    encoder = BoundedQueryEncoder(fail, timeout=1)
    try:
        expected = keyword.lexical(query_sparse_vector("hat"), {2, 3}, 200)
        assert snapshot.rank("hat", {3}, encoder) == [3]
        while not attempts:
            sleep(0.01)
        assert snapshot.rank("hat", {2, 3}, encoder) == expected
        assert attempts == [True]
        assert snapshot.rank("hat", {2, 3}, encoder) == expected
        assert attempts == [True]
    finally:
        encoder.close()


def test_timed_out_inference_keeps_the_slot_until_it_finishes(qdrant_store):
    started, release, finished = Event(), Event(), Event()
    queries = []

    class SlowEncoder:
        def encode(self, texts):
            queries.extend(texts)
            started.set()
            if not release.wait(timeout=2):
                raise TimeoutError
            finished.set()
            return np.stack([axis(0)])

    seed_points(qdrant_store, [(1, "hat", axis(0)), (2, "shoe", axis(1))])
    snapshot = SearchEngine(qdrant_store)
    encoder = BoundedQueryEncoder(SlowEncoder, timeout=0.05)
    try:
        encoder.warm().result(timeout=1)
        assert snapshot.rank("hat", {1, 2}, encoder) == [1]
        assert started.wait(timeout=1)
        assert snapshot.rank("shoe", {1, 2}, encoder) == [2]
        assert queries == ["hat"]
    finally:
        release.set()
        assert finished.wait(timeout=1)
        encoder.close()


def test_cold_model_load_returns_before_attempting_query_inference(qdrant_store):
    loading, release = Event(), Event()
    fake = FakeEncoder()

    def load():
        loading.set()
        assert release.wait(timeout=2)
        return fake

    seed_points(qdrant_store, [(1, "hat", axis(1)), (2, "shoe", axis(0))])
    snapshot = SearchEngine(qdrant_store)
    encoder = BoundedQueryEncoder(load, timeout=1)
    task = encoder.warm()
    try:
        assert loading.wait(timeout=1)
        assert snapshot.rank("hat", {1, 2}, encoder) == [1]
        assert not task.done() and not fake.batches
        release.set()
        task.result(timeout=1)
        assert snapshot.rank("hat", {1, 2}, encoder) == [1, 2]
    finally:
        release.set()
        encoder.close()


def test_backfill_skips_current_vectors_and_excludes_stale_input(catalog, qdrant_store):
    _, session = catalog
    rebuild_search_index(session)
    product_ids = list(session.scalars(select(SearchDocument.product_id).order_by(SearchDocument.product_id).limit(2)))
    session.execute(delete(SearchDocument).where(SearchDocument.product_id.not_in(product_ids)))
    session.commit()

    sessions = sessionmaker(bind=session.get_bind(), join_transaction_mode="create_savepoint")
    fake = FakeEncoder()
    assert backfill_embeddings(sessions, fake, batch_size=2) == 2
    assert len(fake.batches[0]) == 2
    assert backfill_embeddings(sessions, fake) == 0
    assert len(fake.batches) == 1
    generation = session.scalar(select(SearchIndexState.generation))
    sync(session, qdrant_store)
    assert dense_ids(qdrant_store) == set(product_ids)

    document = session.get(SearchDocument, product_ids[0])
    document.category_name = "Changed English category"
    text = document_text(document)
    assert text is not None
    new_hash = input_hash(text)
    session.commit()
    sync(session, qdrant_store)
    assert dense_ids(qdrant_store) == {product_ids[1]}
    session.rollback()

    assert backfill_embeddings(sessions, fake) == 1
    stored = session.get(ProductTextEmbedding, (product_ids[0], MODEL_VERSION))
    assert stored.input_hash == new_hash
    assert session.scalar(select(SearchIndexState.generation)) == generation + 1

    document = session.get(SearchDocument, product_ids[0])
    document.category_name = " "
    title = document.title
    session.commit()
    sync(session, qdrant_store)
    assert dense_ids(qdrant_store) == {product_ids[1]}
    assert SearchEngine(qdrant_store).rank(title, {product_ids[0]}) == [product_ids[0]]
    assert backfill_embeddings(sessions, fake) == 0


def test_query_vectors_are_cached_and_counted(qdrant_store):
    fake = FakeEncoder()
    seed_points(qdrant_store, [(1, "hat", axis(0)), (2, "shoe", axis(1))])
    snapshot = SearchEngine(qdrant_store)
    encoder = BoundedQueryEncoder(lambda: fake, timeout=1, cache_size=1)
    try:
        encoder.warm().result(timeout=1)
        first = snapshot.rank("hat", {1, 2}, encoder)
        assert snapshot.rank("hat", {1, 2}, encoder) == first
        assert fake.batches == [["hat"]]
        snapshot.rank("shoe", {1, 2}, encoder)
        snapshot.rank("hat", {1, 2}, encoder)
        assert fake.batches == [["hat"], ["shoe"], ["hat"]]
        assert encoder.stats() == {"queries": 4, "cache_hits": 1, "semantic_fallbacks": 0, "cache_entries": 1,
                                   "cache_size": 1}
    finally:
        encoder.close()
    disabled = BoundedQueryEncoder(lambda: fake, timeout=1, cache_size=0)
    try:
        disabled.warm().result(timeout=1)
        disabled.embed("hat")
        disabled.embed("hat")
        assert disabled.stats()["cache_hits"] == 0
    finally:
        disabled.close()
