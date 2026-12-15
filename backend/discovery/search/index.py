import hashlib
import logging
from collections.abc import Callable

import numpy as np
from sqlalchemy import and_, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Category, Product

from .bm25 import SPARSE_VERSION, document_sparse_vector, tokenize
from .embeddings import DIMENSIONS, MODEL_VERSION, embedding_text, input_hash
from .models import ProductTextEmbedding, SearchDocument, SearchIndexState
from .qdrant import QdrantStore

logger = logging.getLogger(__name__)


def lock_index_generation(session: Session) -> SearchIndexState:
    session.execute(
        insert(SearchIndexState)
        .values(id=1, generation=1)
        .on_conflict_do_nothing(index_elements=[SearchIndexState.id])
    )
    state = session.get(SearchIndexState, 1, with_for_update=True)
    assert state is not None
    return state


def project_documents(session: Session, *criteria) -> int:
    # All writers hold the generation row first. Lock source rows through the upsert
    # so product and category versions cannot change between the read and the write.
    columns = ("title", "category_name", "brand", "description", "product_version", "category_version", "active")
    source = (
        select(
            Product.id, Product.name, Category.name, Product.brand, Product.description,
            Product.version, Category.version, Product.status == "active",
        )
        .join(Product.category)
        .where(*criteria)
        .order_by(Product.id)
        .with_for_update(read=True, of=(Product, Category))
    )
    change = insert(SearchDocument).from_select(("product_id", *columns), source)
    table = SearchDocument.__table__
    return session.execute(change.on_conflict_do_update(
        index_elements=[SearchDocument.product_id],
        set_={name: change.excluded[name] for name in columns},
        where=tuple_(*(table.c[name] for name in columns)).is_distinct_from(
            tuple_(*(change.excluded[name] for name in columns)),
        ),
    )).rowcount


def rebuild_search_index(session: Session) -> int:
    state = lock_index_generation(session)
    project_documents(session)
    # An explicit rebuild also refreshes any read process holding an older snapshot.
    state.generation += 1
    return state.generation


SYNC_BATCH = 256
# Bump when the point payload changes shape, so the next sync rewrites every point.
PAYLOAD_VERSION = "title-category-v2"


def point_hash(title: str, category_name: str, brand: str | None, vector_hash: str) -> str:
    # The description is neither embedded nor part of the BM25 text, so editing it never rewrites a point.
    fields = (SPARSE_VERSION, PAYLOAD_VERSION, title, category_name, brand or "", vector_hash)
    return hashlib.sha256("\x1f".join(fields).encode("utf-8")).hexdigest()


def sync_qdrant(sessions: Callable[[], Session], store: QdrantStore) -> tuple[int, int]:
    """Make the Qdrant collection match the active search documents. Returns (upserted, deleted).

    Idempotent: a point is rewritten only when its document text or vector input changed, so any
    number of workers, retries, or replays converge on the same collection.
    """
    with sessions() as session:
        rows = session.execute(
            select(
                SearchDocument.product_id, SearchDocument.title, SearchDocument.category_name,
                SearchDocument.brand, SearchDocument.description, ProductTextEmbedding.input_hash,
            ).outerjoin(ProductTextEmbedding, and_(
                SearchDocument.product_id == ProductTextEmbedding.product_id,
                ProductTextEmbedding.model_version == MODEL_VERSION,
            )).where(SearchDocument.active.is_(True))
        ).all()

    wanted = {}
    for row in rows:
        fields = (row.title, row.category_name, row.brand, row.description)
        text = embedding_text(*fields)
        vector_hash = row.input_hash if text is not None and row.input_hash == input_hash(text) else ""
        wanted[row.product_id] = (row, vector_hash, point_hash(row.title, row.category_name, row.brand, vector_hash))

    existing = store.existing_hashes()
    stale = [product_id for product_id, (_, _, digest) in wanted.items() if existing.get(product_id) != digest]
    removed = [product_id for product_id in existing if product_id not in wanted]
    store.delete(removed)

    upserted = 0
    for start in range(0, len(stale), SYNC_BATCH):
        batch = stale[start:start + SYNC_BATCH]
        with sessions() as session:
            vectors = dict(session.execute(
                select(ProductTextEmbedding.product_id, ProductTextEmbedding.embedding).where(
                    ProductTextEmbedding.product_id.in_([i for i in batch if wanted[i][1]]),
                    ProductTextEmbedding.model_version == MODEL_VERSION,
                    ProductTextEmbedding.input_hash.in_({wanted[i][1] for i in batch if wanted[i][1]}),
                )
            ).all())
        points = []
        for product_id in batch:
            row, vector_hash, digest = wanted[product_id]
            # Same lexical text as the demo: title, brand and category.
            vector = {"bm25": document_sparse_vector(" ".join(
                field for field in (row.title, row.brand, row.category_name) if field))}
            if vector_hash:
                dense = np.asarray(vectors.get(product_id, ()), dtype=np.float32)
                if dense.shape != (DIMENSIONS,) or not np.isfinite(dense).all():
                    continue  # The vector changed during the read. The next generation retries this product.
                vector["dense"] = dense.tolist()
            points.append({
                "id": product_id, "vector": vector,
                "payload": {"product_id": product_id, "doc_hash": digest, "title": row.title,
                            "category": row.category_name, "title_norm": " ".join(tokenize(row.title))},
            })
        store.upsert(points)
        upserted += len(points)
    if upserted or removed:
        logger.info("search_qdrant_synced upserted=%d deleted=%d", upserted, len(removed))
    return upserted, len(removed)
