from types import SimpleNamespace
from uuid import uuid4

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.database import get_session
from backend.app.main import app
from backend.commerce.catalog.models import Category, Product
from backend.discovery.search import main as search_service
from backend.discovery.search import routes as search_routes
from backend.discovery.search import submissions
from backend.discovery.search.bm25 import document_sparse_vector, query_sparse_vector
from backend.discovery.search.qdrant import QdrantStore
from backend.discovery.search.models import SearchPhrase, SearchSubmission
from backend.discovery.search.ranking import PREVIEW_SEMANTIC_TIMEOUT, SearchEngine
from backend.messaging.outbox import OutboxEvent

from search_helpers import axis, reindex, seed_points, sync


@pytest.fixture
def search(catalog, qdrant_store, monkeypatch):
    public, session = catalog
    monkeypatch.setattr(search_service, "engine", SearchEngine(qdrant_store))
    reindex(session, qdrant_store)
    monkeypatch.setitem(search_service.app.dependency_overrides, get_session, app.dependency_overrides[get_session])
    internal = TestClient(search_service.app)

    def forward(url, *, json, **_options):
        path = httpx.URL(url).path
        assert path in {"/internal/v1/search", "/internal/v1/search/previews"}
        return internal.post(path, json=json)

    monkeypatch.setattr(httpx, "post", forward)
    try:
        yield public, session
    finally:
        internal.close()


def test_sparse_vectors_fold_accents_and_the_query_has_one_weight_per_term():
    assert document_sparse_vector("Café mug")["indices"] == document_sparse_vector("cafe MUG")["indices"]
    assert query_sparse_vector("CAFÉ cafe")["values"] == [1.0]
    assert query_sparse_vector("...") is None
    assert query_sparse_vector("the shirts") == query_sparse_vector("shirt")


def test_present_puts_in_stock_first_and_keeps_one_listing_per_title():
    def product(name, in_stock):
        return SimpleNamespace(name=name, in_stock=in_stock)

    ranked = [product("A", False), product("B", True), product("A", True), product("C", False), product("B", True)]
    assert [(p.name, p.in_stock) for p in search_routes.present(ranked)] == [("B", True), ("A", True), ("C", False)]


def test_ranking_applies_eligibility_accent_folding_and_stable_filtering(qdrant_store):
    seed_points(qdrant_store, [(3, "Café mug", None), (1, "Cafe mug", None), (2, "wireless headphones", None)])
    engine = SearchEngine(qdrant_store)
    assert sorted(engine.rank("CAFÉ", {1, 2, 3})) == [1, 3]
    assert engine.rank("cafe", {2, 3}) == [3]
    assert engine.rank("headphones", {1, 3}) == []
    assert engine.rank("headphones", None) == [2]
    assert engine.rank("headphones", set()) == []


def test_seeded_search_applies_combined_filters_and_opens_product(search):
    client, session = search
    product = session.scalar(select(Product).where(Product.name.startswith("Samsung Galaxy Note 5 N920T")).limit(1))
    params = {
        "q": "Samsung Galaxy Note 5 N920T",
        "category": "dien-tu",
        "min_price_vnd": str(product.unit_price),
        "max_price_vnd": str(product.unit_price),
        "brand": product.brand.lower(),
        "province_code": "01",
    }
    response = client.get("/api/v1/search", params=params)
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert str(product.id) in {item["id"] for item in response.json()["items"]}
    assert client.get(f"/api/v1/products/{product.id}").status_code == 200
    response = client.get("/api/v1/search", params={**params, "province_code": "79"})
    assert response.json() == {"items": [], "next_offset": None, "total_count": 0}
    response = client.get("/api/v1/search", params={**params, "province_code": " 01"})
    assert response.json() == {"items": [], "next_offset": None, "total_count": 0}

    product.unit_price += 1
    session.commit()
    response = client.get("/api/v1/search", params=params)
    assert str(product.id) not in {item["id"] for item in response.json()["items"]}


def test_one_character_search_and_paging(search):
    client, _ = search
    first = client.get("/api/v1/search", params={"q": "x", "limit": 1}).json()
    assert len(first["items"]) == 1 and first["next_offset"] == 1
    second = client.get("/api/v1/search", params={"q": "x", "limit": 1, "offset": 1}).json()
    assert len(second["items"]) == 1
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert client.get("/api/v1/search?q=wireless&category=missing-category").status_code == 404
    assert client.get("/api/v1/search?q=...").json() == {"items": [], "next_offset": None, "total_count": 0}


def test_product_withdrawn_after_ranking_is_not_returned(search, monkeypatch):
    client, session = search
    product = session.scalar(select(Product).where(Product.name.startswith("Samsung Galaxy Note 5 N920T")).limit(1))
    product_id = product.id
    rank = search_routes.request_ranking

    def withdraw_after_ranking(request):
        result = rank(request)
        assert product_id in result.product_ids
        product.status = "withdrawn"
        session.commit()
        return result

    monkeypatch.setattr(search_routes, "request_ranking", withdraw_after_ranking)
    response = client.get("/api/v1/search?q=Samsung+Galaxy+Note+5+N920T")
    assert response.status_code == 200
    assert str(product_id) not in {item["id"] for item in response.json()["items"]}


@pytest.mark.parametrize("query", [
    "q=", "q=%20%20", "q=speaker%00", "q=speaker&min_price_vnd=2&max_price_vnd=1",
    "q=speaker&max_price_vnd=9223372036854775808", "q=speaker&offset=401",
])
def test_invalid_search_parameters(query):
    with TestClient(app) as client:
        response = client.get(f"/api/v1/search?{query}")
        assert response.status_code == 422
        assert response.headers["Cache-Control"] == "no-store"


def test_search_service_failure_returns_generic_503(catalog, monkeypatch):
    client, _ = catalog

    def fail(*_args, **_kwargs):
        raise httpx.ConnectError("private connection details")

    monkeypatch.setattr(httpx, "post", fail)
    response = client.get("/api/v1/search?q=phone")
    assert response.status_code == 503
    assert response.json() == {"detail": "Search temporarily unavailable"}
    assert response.headers["Cache-Control"] == "no-store"


def test_search_startup_reports_unreachable_qdrant(monkeypatch, caplog):
    monkeypatch.setattr(search_service, "engine", SearchEngine(QdrantStore("http://127.0.0.1:1")))
    with TestClient(search_service.app) as client:
        assert client.get("/internal/v1/health").status_code == 200
        response = client.post("/internal/v1/search", json={"q": "hat", "eligible_ids": [1]})
        assert response.status_code == 503
    assert "Search could not reach Qdrant" in caplog.text


def test_public_and_internal_api_paths_are_versioned(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert all(path.startswith(("/api/v1/", "/api/v2/")) for path in app.openapi()["paths"])
    assert all(path.startswith("/internal/v1/") for path in search_service.app.openapi()["paths"])

    with TestClient(app) as public, TestClient(search_service.app) as internal:
        assert public.get("/api/health").status_code == 404
        assert public.get("/api/search").status_code == 404
        assert public.get("/api/search/previews").status_code == 404
        assert public.post("/api/search-submissions").status_code == 404
        assert internal.get("/health").status_code == 404
        assert internal.post("/internal/search").status_code == 404
        assert internal.post("/internal/search/previews").status_code == 404


def test_sync_adds_updates_and_removes_points(catalog, qdrant_store):
    _, session = catalog
    category = session.scalar(select(Category).where(Category.slug == "dien-thoai-va-phu-kien"))
    product = session.scalar(select(Product).where(Product.category_id == category.id).limit(1))
    product_id = product.id
    engine = SearchEngine(qdrant_store)
    reindex(session, qdrant_store)
    assert engine.rank("zyzzyspecialtoken", {product_id}) == []
    assert sync(session, qdrant_store) == (0, 0)

    product.name = "zyzzyspecialtoken"
    reindex(session, qdrant_store)
    assert engine.rank("zyzzyspecialtoken", {product_id}) == [product_id]

    product.status = "withdrawn"
    assert reindex(session, qdrant_store) == (0, 1)
    assert engine.rank("zyzzyspecialtoken", None) == []


def test_preview_lengths_scope_and_live_category_order(search):
    client, session = search
    root = Category(name="A category", slug="preview-root")
    child = Category(name="Another category", slug="preview-child", parent=root)
    session.add_all([
        child,
        Category(name="Test CAFÉ tools", slug="preview-later"),
        Category(name="Café tools", slug="preview-prefix"),
        Category(name="CAFÉ", slug="preview-exact"),
    ])
    shop_id = session.scalar(select(Product.shop_id).limit(1))
    session.add_all([
        Product(name="Scarlet Caféster", description="", shop_id=shop_id, unit_price=100,
                category=child, status="active"),
        Product(name="Arctic Caféster", description="", shop_id=shop_id, unit_price=100,
                category=child, status="withdrawn"),
    ])
    reindex(session, search_service.engine.store)

    def get(query, category="preview-root"):
        response = client.get("/api/v1/search/previews", params={"q": query, "category": category})
        assert response.status_code == 200, response.text
        assert response.headers["Cache-Control"] == "no-store"
        return response.json()

    single = get("c")
    assert not single["products"] and single["categories"]
    for query in ("CA", "  cAf  ", "cafe"):
        assert [product["name"] for product in get(query)["products"]] == ["Scarlet Caféster"]
    assert [match["slug"] for match in get("cafe")["categories"]][:3] == [
        "preview-exact", "preview-prefix", "preview-later",
    ]
    assert get("caf", "preview-exact")["products"] == []
    assert client.get("/api/v1/search/previews?q=caf&category=unknown").status_code == 404
    assert client.get("/api/v1/search/previews?q=%20").status_code == 422


def test_preview_fuses_three_paths_and_preserves_best_unfinished_prefix(qdrant_store):
    class Encoder:
        def embed(self, query, *, timeout):
            assert query == "caf"
            assert timeout == PREVIEW_SEMANTIC_TIMEOUT
            return axis(0)

    seed_points(qdrant_store, [(product_id, "unrelated", axis(0), "caf") for product_id in range(1, 8)]
                + [(8, "cafeteria", None, "unrelated"), (9, "cafeteria", None, "unrelated"), (10, "caf", None, "unrelated")])
    engine = SearchEngine(qdrant_store)
    assert engine.preview_rank("ca", set(range(1, 9)), Encoder()) == [8]
    assert engine.preview_rank("caf", set(range(1, 9)), Encoder())[:6] == [1, 2, 3, 4, 5, 8]
    assert engine.preview_rank("caf", {*range(1, 8), 10}, Encoder())[:6] == [1, 2, 3, 4, 5, 6]


def test_search_submissions_are_idempotent_and_share_normalized_phrases(search):
    client, session = search
    first, second = uuid4(), uuid4()
    before = session.scalar(select(func.count()).select_from(OutboxEvent))
    payload = {"submission_id": str(first), "query": "  ＣＡＦÉ   Press  "}
    response = client.post("/api/v1/search-submissions", json=payload)
    assert response.status_code == 204 and not response.content
    assert client.post("/api/v1/search-submissions", json={**payload, "query": payload["query"].strip()}).status_code == 204
    assert client.post("/api/v1/search-submissions", json={**payload, "query": "Unused conflict phrase"}).status_code == 409
    assert client.post("/api/v1/search-submissions", json={"submission_id": str(second), "query": "café press"}).status_code == 204
    assert client.post("/api/v1/search-submissions", json={**payload, "query": " "}).status_code == 422
    assert client.get("/api/v1/search", params={"q": "hat"}).status_code == 200
    assert client.get("/api/v1/search", params={"q": "hat", "offset": 1}).status_code == 200
    assert client.get("/api/v1/search/previews", params={"q": "hat"}).status_code == 200

    first_row = session.get(SearchSubmission, first)
    assert first_row.query == "ＣＡＦÉ   Press"
    assert first_row.shopper_id is None
    assert first_row.phrase_id == session.get(SearchSubmission, second).phrase_id
    assert session.get(SearchPhrase, first_row.phrase_id).normalized_phrase == "café press"
    assert session.scalar(select(SearchPhrase).where(SearchPhrase.normalized_phrase == "unused conflict phrase")) is None
    assert session.scalar(select(func.count()).select_from(OutboxEvent)) == before + 2
    events = session.scalars(
        select(OutboxEvent).where(OutboxEvent.payload["submission_id"].astext.in_([str(first), str(second)]))
    ).all()
    assert {event.payload["submission_id"] for event in events} == {str(first), str(second)}
    assert all(event.routing_key == "search.submitted" and event.schema_version == 1
               and event.published_at is None for event in events)


def test_submission_rolls_back_if_outbox_cannot_commit(catalog, monkeypatch):
    client, session = catalog
    submission_id = uuid4()
    before = session.scalar(select(func.count()).select_from(OutboxEvent))
    append = submissions.append_event

    def fail_after_append(request_session, *args):
        append(request_session, *args)
        request_session.flush()
        raise RuntimeError("Simulated transaction failure")

    monkeypatch.setattr(submissions, "append_event", fail_after_append)
    with pytest.raises(RuntimeError, match="Simulated transaction failure"):
        client.post("/api/v1/search-submissions", json={"submission_id": str(submission_id), "query": "Rollback fixture"})
    assert session.get(SearchSubmission, submission_id) is None
    assert session.scalar(select(SearchPhrase).where(SearchPhrase.normalized_phrase == "rollback fixture")) is None
    assert session.scalar(select(func.count()).select_from(OutboxEvent)) == before
