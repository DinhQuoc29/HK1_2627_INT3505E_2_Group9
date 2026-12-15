import os
from collections.abc import Iterable
from typing import Any

import httpx

from .embeddings import DIMENSIONS

COLLECTION = "products"
SCROLL_PAGE = 1000
DEFAULT_URL = "http://127.0.0.1:56333"


def ordered_points(points: list[dict]) -> list[dict]:
    """Best score first. Equal scores keep product ID order so identical queries page consistently."""
    return sorted(points, key=lambda point: (-point["score"], int(point["id"])))


def ordered_ids(points: list[dict]) -> list[int]:
    return [int(point["id"]) for point in ordered_points(points)]


def point_text(point: dict) -> tuple[str, str | None] | None:
    """The title and category stored with a point, or None for a point written before they were stored."""
    payload = point.get("payload") or {}
    return (payload["title"], payload.get("category")) if payload.get("title") else None


def eligible_filter(eligible_ids: set[int] | None) -> dict | None:
    return {"must": [{"has_id": sorted(eligible_ids)}]} if eligible_ids is not None else None


class QdrantStore:
    """The products collection: a dense MiniLM vector and a BM25 sparse vector per active product.

    PostgreSQL stays the source of truth. This collection is a projection kept current by the search worker.
    """

    def __init__(self, url: str | None = None, collection: str = COLLECTION, timeout: float = 5.0) -> None:
        base = (url or os.environ.get("QDRANT_URL") or DEFAULT_URL).rstrip("/")
        self.collection = collection
        self._client = httpx.Client(base_url=base, timeout=httpx.Timeout(timeout, connect=0.5), trust_env=False)

    def close(self) -> None:
        self._client.close()

    def _post(self, path: str, body: dict, *, timeout: float | None = None) -> Any:
        response = self._client.post(f"/collections/{self.collection}{path}", json=body,
                                     **({"timeout": timeout} if timeout is not None else {}))
        response.raise_for_status()
        return response.json()["result"]

    def _put(self, path: str, body: dict) -> Any:
        response = self._client.put(f"/collections/{self.collection}{path}", json=body)
        response.raise_for_status()
        return response.json()["result"]

    def ensure_collection(self) -> None:
        exists = self._client.get(f"/collections/{self.collection}/exists")
        exists.raise_for_status()
        if not exists.json()["result"]["exists"]:
            self._put("", {
                "vectors": {"dense": {"size": DIMENSIONS, "distance": "Cosine"}},
                "sparse_vectors": {"bm25": {"modifier": "idf"}},
            })
        # Creating an index that already exists is a no-op.
        self._put("/index?wait=true", {"field_name": "product_id", "field_schema": "integer"})
        self._put("/index?wait=true", {"field_name": "title_norm", "field_schema": {
            "type": "text", "tokenizer": "prefix", "min_token_len": 1, "max_token_len": 15, "lowercase": True,
        }})

    def drop(self) -> None:
        self._client.delete(f"/collections/{self.collection}").raise_for_status()

    def existing_hashes(self) -> dict[int, str]:
        hashes: dict[int, str] = {}
        offset = None
        while True:
            page = self._post("/points/scroll", {
                "limit": SCROLL_PAGE, "offset": offset, "with_payload": ["doc_hash"], "with_vector": False,
            })
            for point in page["points"]:
                hashes[int(point["id"])] = (point.get("payload") or {}).get("doc_hash", "")
            offset = page.get("next_page_offset")
            if offset is None:
                return hashes

    def upsert(self, points: list[dict]) -> None:
        if points:
            self._put("/points?wait=true", {"points": points})

    def delete(self, product_ids: Iterable[int]) -> None:
        ids = list(product_ids)
        if ids:
            self._post("/points/delete?wait=true", {"points": ids})

    def _query(self, vector: Any, using: str, eligible_ids: set[int] | None, limit: int, *,
               timeout: float | None = None, with_text: bool = False) -> list[dict]:
        if eligible_ids is not None and not eligible_ids:
            return []
        body = {"query": vector, "using": using, "limit": limit,
                "with_payload": ["title", "category"] if with_text else False}
        if (condition := eligible_filter(eligible_ids)) is not None:
            body["filter"] = condition
        return ordered_points(self._post("/points/query", body, timeout=timeout)["points"])

    def lexical(self, sparse: dict, eligible_ids: set[int] | None, limit: int) -> list[int]:
        return ordered_ids(self._query(sparse, "bm25", eligible_ids, limit))

    def lexical_points(self, sparse: dict, eligible_ids: set[int] | None, limit: int) -> list[dict]:
        return self._query(sparse, "bm25", eligible_ids, limit, with_text=True)

    def semantic(self, vector: Any, eligible_ids: set[int] | None, limit: int) -> list[int]:
        return ordered_ids(self._query([float(value) for value in vector], "dense", eligible_ids, limit))

    def hybrid(self, sparse: dict, vector: Any, eligible_ids: set[int] | None, limit: int, branch_limit: int) -> list[int]:
        return ordered_ids(self.hybrid_points(sparse, vector, eligible_ids, limit, branch_limit, with_text=False))

    def hybrid_points(self, sparse: dict, vector: Any, eligible_ids: set[int] | None, limit: int, branch_limit: int,
                      *, with_text: bool = True) -> list[dict]:
        """One request: both branches are filtered during retrieval, then fused with Qdrant's reciprocal rank fusion."""
        if eligible_ids is not None and not eligible_ids:
            return []
        condition = eligible_filter(eligible_ids)
        branches = [
            {"query": sparse, "using": "bm25", "limit": branch_limit},
            {"query": [float(value) for value in vector], "using": "dense", "limit": branch_limit},
        ]
        if condition is not None:
            for branch in branches:
                branch["filter"] = condition
        body = {"prefetch": branches, "query": {"fusion": "rrf"}, "limit": limit,
                "with_payload": ["title", "category"] if with_text else False}
        return ordered_points(self._post("/points/query", body)["points"])

    def title_matches(self, normalized_prefix: str, eligible_ids: set[int] | None, limit: int) -> list[tuple[int, str]]:
        """Products whose normalized title contains every prefix token, in product ID order."""
        if eligible_ids is not None and not eligible_ids:
            return []
        must: list[dict] = [{"key": "title_norm", "match": {"text": normalized_prefix}}]
        if eligible_ids is not None:
            must.append({"has_id": sorted(eligible_ids)})
        page = self._post("/points/scroll", {
            "filter": {"must": must}, "limit": limit, "order_by": "product_id",
            "with_payload": ["title"], "with_vector": False,
        })
        return [(int(point["id"]), point["payload"]["title"]) for point in page["points"]]
