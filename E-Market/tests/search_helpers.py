import numpy as np
from sqlalchemy.orm import Session, sessionmaker

from backend.discovery.search.bm25 import document_sparse_vector, tokenize
from backend.discovery.search.embeddings import DIMENSIONS
from backend.discovery.search.index import rebuild_search_index, sync_qdrant


def axis(position):
    vector = np.zeros(DIMENSIONS, dtype=np.float32)
    vector[position] = 1
    return vector


def seed_points(store, rows):
    """rows: (product_id, title, dense vector or None[, lexical text]). Writes products straight into a test collection."""
    store.upsert([
        {"id": product_id, "vector": {"bm25": document_sparse_vector(text[0] if text else title),
                                      **({"dense": dense.tolist()} if dense is not None else {})},
         "payload": {"product_id": product_id, "doc_hash": "", "title": title, "title_norm": " ".join(tokenize(title))}}
        for product_id, title, dense, *text in rows
    ])


def sync(session: Session, store):
    return sync_qdrant(sessionmaker(bind=session.get_bind(), join_transaction_mode="create_savepoint"), store)


def reindex(session: Session, store):
    rebuild_search_index(session)
    session.commit()
    return sync(session, store)


def dense_ids(store) -> set[int]:
    """Product IDs whose point currently holds a dense vector."""
    response = store._client.post(f"/collections/{store.collection}/points/scroll",
                                  json={"limit": 1000, "with_vector": ["dense"], "with_payload": False})
    response.raise_for_status()
    return {int(point["id"]) for point in response.json()["result"]["points"] if point.get("vector", {}).get("dense")}
