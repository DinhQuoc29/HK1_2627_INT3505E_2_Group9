import logging
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.app.database import DatabaseUnavailable, get_session
from backend.commerce.catalog.queries import list_categories
from backend.commerce.catalog.schemas import CatalogError

from .embeddings import MODEL_VERSION, BoundedQueryEncoder
from .qdrant import QdrantStore
from .ranking import SearchEngine, category_previews
from .rerank import BoundedReranker
from .schemas import QueryEmbeddingRequest, QueryEmbeddingResponse, RankedPreviews, RankedProducts, RankRequest

logger = logging.getLogger(__name__)
engine = SearchEngine(QdrantStore())


def query_encoder(request: Request) -> BoundedQueryEncoder | None:
    return request.app.state.query_encoder


def result_reranker(request: Request) -> BoundedReranker | None:
    return request.app.state.reranker


@asynccontextmanager
async def lifespan(app: FastAPI):
    encoder = BoundedQueryEncoder()
    reranker = BoundedReranker() if os.environ.get("EMARKET_RERANK", "1") != "0" else None
    app.state.query_encoder = encoder
    app.state.reranker = reranker
    try:
        try:
            await run_in_threadpool(engine.store.ensure_collection)
            encoder.warm()
            if reranker is not None:
                reranker.warm()
        except httpx.HTTPError:
            logger.warning("Search could not reach Qdrant. Check QDRANT_URL and start it with: docker compose up -d qdrant")
        yield
    finally:
        encoder.close()
        if reranker is not None:
            reranker.close()
        app.state.query_encoder = None
        app.state.reranker = None


app = FastAPI(title="E-Market Search", lifespan=lifespan)
app.state.query_encoder = None
app.state.reranker = None


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(_request: Request, _error: DatabaseUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "Search temporarily unavailable"})


@app.get("/internal/v1/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/internal/v1/metrics")
def metrics(encoder: Annotated[BoundedQueryEncoder | None, Depends(query_encoder)],
            reranker: Annotated[BoundedReranker | None, Depends(result_reranker)]) -> dict[str, int]:
    """Counters since start: semantic fallbacks used keyword ranking only; rerank fallbacks kept the hybrid order."""
    return {**(encoder.stats() if encoder is not None else {}), **(reranker.stats() if reranker is not None else {})}


@app.post("/internal/v1/embeddings/query", operation_id="embedSearchQuery",
          responses={503: {"model": CatalogError, "description": "MiniLM temporarily unavailable"}})
def embed_search_query(request: QueryEmbeddingRequest,
                       encoder: Annotated[BoundedQueryEncoder | None, Depends(query_encoder)]) -> QueryEmbeddingResponse:
    result = encoder.embed(request.text) if encoder is not None else None
    if result is None:
        raise HTTPException(503, "Query embedding temporarily unavailable")
    return QueryEmbeddingResponse(model_version=MODEL_VERSION, embedding=result.tolist())


def ranked[Result](search: Callable[[], Result]) -> Result:
    try:
        return search()
    except httpx.HTTPError:
        raise HTTPException(503, "Search index unavailable") from None


@app.post(
    "/internal/v1/search",
    operation_id="rankProducts",
    responses={503: {"model": CatalogError, "description": "Search index unavailable"}},
)
def rank_products(
    request: RankRequest,
    encoder: Annotated[BoundedQueryEncoder | None, Depends(query_encoder)],
    reranker: Annotated[BoundedReranker | None, Depends(result_reranker)],
) -> RankedProducts:
    eligible = set(request.eligible_ids) if request.eligible_ids is not None else None
    return RankedProducts(product_ids=ranked(lambda: engine.rank(request.q, eligible, encoder, reranker)))


@app.post(
    "/internal/v1/search/previews",
    operation_id="rankSearchPreviews",
    responses={503: {"model": CatalogError, "description": "Search index unavailable"}},
)
def rank_search_previews(
    request: RankRequest,
    session: Annotated[Session, Depends(get_session)],
    encoder: Annotated[BoundedQueryEncoder | None, Depends(query_encoder)],
) -> RankedPreviews:
    categories = list_categories(session)
    session.rollback()
    eligible = set(request.eligible_ids) if request.eligible_ids is not None else None
    return RankedPreviews(
        product_ids=ranked(lambda: engine.preview_rank(request.q, eligible, encoder)),
        categories=category_previews(request.q, categories),
    )
