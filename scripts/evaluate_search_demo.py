"""Measure search relevance on the 20,000-product demo catalog.

Every method's top 10 for each frozen query is pooled. Pairs without a grade are graded once by an LLM,
blind to the method and the rank, and saved in the fixture, so later runs only grade new candidates.

    uv run --locked --env-file .env python -m scripts.evaluate_search_demo --grade   # grade, then score
    uv run --locked --env-file .env python -m scripts.evaluate_search_demo           # score only
"""

import argparse
import hashlib
import json
import math
import os
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from statistics import mean, median

import httpx
from huggingface_hub import HfApi
from sqlalchemy import select

from backend.app.database import get_session_factory
from backend.commerce.catalog.models import Category, Product
from backend.discovery.search.bm25 import CANDIDATE_LIMIT, query_sparse_vector
from backend.discovery.search.embeddings import MiniLMEncoder
from backend.discovery.search.qdrant import QdrantStore
from backend.discovery.search.ranking import FUSED_LIMIT, rerank_text
from backend.discovery.search.rerank import RERANK_DEPTH, CrossEncoder, rerank_order

FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "search_relevance_demo.json"
DEPTH = 10
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
JUDGE_PROMPT = """\
You grade search results for an online store. For the shopper's query and intent, grade every listing:
3 = exactly what the shopper wants; 2 = a good substitute or a closely matching variant; 1 = related but not \
what was asked for (an accessory for it, the wrong audience, the wrong type); 0 = irrelevant.
Judge only from the listing text. A product for the wrong audience (women's item for a men's query, kids' item \
for an adult query) is at most 1. An accessory of the requested product (a stand, a case, a charger) is at most 1 \
unless the query asks for the accessory."""


def ndcg(ranked: list[str], grades: dict[str, int], cutoff: int = DEPTH) -> float | None:
    def dcg(values: list[int]) -> float:
        return sum((2 ** grade - 1) / math.log2(position + 2) for position, grade in enumerate(values[:cutoff]))

    ideal = dcg(sorted(grades.values(), reverse=True))
    return dcg([grades.get(item, 0) for item in ranked[:cutoff]]) / ideal if ideal else None


def precision(ranked: list[str], grades: dict[str, int], cutoff: int = 5) -> float:
    return sum(grades.get(item, 0) >= 2 for item in ranked[:cutoff]) / cutoff


def unique_titles(ranked: list[int], titles: dict[int, str]) -> list[int]:
    """The storefront shows one listing per title (colour and size variants are separate products)."""
    seen, result = set(), []
    for product_id in ranked:
        if titles[product_id] not in seen:
            seen.add(titles[product_id])
            result.append(product_id)
    return result


def judge(query: dict, candidates: list[dict], api_key: str) -> dict[str, int]:
    listing = [{"n": index, "title": item["title"][:220], "category": item["category"], "brand": item["brand"]}
               for index, item in enumerate(candidates)]
    schema = {"type": "object", "additionalProperties": False, "required": ["grades"], "properties": {"grades": {
        "type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["n", "grade"],
                                   "properties": {"n": {"type": "integer"}, "grade": {"type": "integer"}}}}}}
    body = {
        "model": "openai/gpt-oss-120b", "reasoning_effort": "medium", "max_completion_tokens": 6000,
        "messages": [{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": json.dumps(
            {"query": query["q"], "intent": query["intent"], "listings": listing}, ensure_ascii=False)}],
        "response_format": {"type": "json_schema", "json_schema": {"name": "grades", "strict": True, "schema": schema}},
    }
    for _ in range(8):
        response = httpx.post(GROQ_URL, headers={"Authorization": f"Bearer {api_key}"}, json=body, timeout=90)
        if response.status_code == 429:
            time.sleep(min(60, int(response.headers.get("retry-after", "20") or 20)) + 1)
            continue
        if response.status_code >= 500 or (response.status_code == 400 and "json_validate" in response.text):
            time.sleep(3)
            continue
        response.raise_for_status()
        grades = json.loads(response.json()["choices"][0]["message"]["content"])["grades"]
        result = {candidates[item["n"]]["source_id"]: item["grade"] for item in grades
                  if 0 <= item["n"] < len(candidates) and item["grade"] in (0, 1, 2, 3)}
        if len(result) == len(candidates):
            return result
    raise RuntimeError(f"Could not grade {query['id']}")


# Candidate rerankers: (label, repository, revision). The service ships the one that scores best.
RERANKERS = [
    ("ms-marco", "cross-encoder/ms-marco-MiniLM-L6-v2", "233902d25c440f23af6f7d6e94d2946bac0bee0a"),
    ("mxbai", "mixedbread-ai/mxbai-rerank-xsmall-v1", "b5c6e9da73abc3711f593f705371cdbe9e0fe422"),
    ("jina", "jinaai/jina-reranker-v1-tiny-en", None),
]
TIMINGS: dict[str, list[float]] = defaultdict(list)


def methods(store: QdrantStore, catalog: dict[int, dict], only: set[str] | None) -> dict[str, Callable[[str], list[int]]]:
    encoder = MiniLMEncoder()
    vectors: dict[str, object] = {}
    fused_cache: dict[str, list[int]] = {}

    def hybrid(query: str) -> list[int]:
        if query not in fused_cache:
            vectors[query] = encoder.encode([query])[0]
            fused_cache[query] = store.hybrid(query_sparse_vector(query), vectors[query], None, FUSED_LIMIT,
                                              CANDIDATE_LIMIT)
        return fused_cache[query]

    def reranker(label: str, scorer: CrossEncoder) -> Callable[[str], list[int]]:
        def rank(query: str) -> list[int]:
            fused = hybrid(query)
            head = fused[:RERANK_DEPTH]
            texts = [rerank_text(catalog[item]["title"], catalog[item]["category"]) for item in head]
            start = time.perf_counter()
            scores = scorer.score(query, texts)
            TIMINGS[label].append((time.perf_counter() - start) * 1000)
            return rerank_order(scores, head) + fused[RERANK_DEPTH:]
        return rank

    result: dict[str, Callable[[str], list[int]]] = {"Hybrid": hybrid}
    for label, repo, revision in RERANKERS:
        if only is None or label in only:
            revision = revision or HfApi().model_info(repo, token=False).sha
            scorer = CrossEncoder(repo, revision, download=True)
            scorer.score("warm up", ["warm up"])
            result[f"Rerank {label}"] = reranker(f"Rerank {label}", scorer)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--grade", action="store_true", help="Grade pooled pairs that have no grade yet")
    parser.add_argument("--rerankers", help="Comma-separated reranker labels to compare (default: all)")
    args = parser.parse_args()
    fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
    with get_session_factory(os.environ["DATABASE_URL"])() as session:
        rows = session.execute(select(Product.id, Product.source, Product.source_product_id, Product.name,
                                      Category.name, Product.brand).join(Product.category)
                               .where(Product.status == "active")).all()
    if len(rows) != fixture["product_count"] or any(row[1] != fixture["catalog"] for row in rows):
        parser.exit(1, "Seed and index the demo catalog before evaluating.\n")
    catalog = {row[0]: {"source_id": row[2], "title": row[3], "category": row[4], "brand": row[5]} for row in rows}
    titles = {product_id: item["title"] for product_id, item in catalog.items()}
    store = QdrantStore()
    rankers = methods(store, catalog, set(args.rerankers.split(",")) if args.rerankers else None)
    rankings = {query["id"]: {name: [catalog[item]["source_id"] for item in unique_titles(rank(query["q"]), titles)]
                              for name, rank in rankers.items()} for query in fixture["queries"]}

    judgments = fixture["judgments"]
    by_source = {item["source_id"]: item for item in catalog.values()}
    missing = {query["id"]: sorted({item for ranked in rankings[query["id"]].values() for item in ranked[:DEPTH]}
                                   - judgments.get(query["id"], {}).keys(),
                                   key=lambda item: hashlib.sha256(f"{query['id']}:{item}".encode()).digest())
               for query in fixture["queries"]}
    if args.grade:
        api_key = os.environ["GROQ_API_KEY"]
        for query in fixture["queries"]:
            if missing[query["id"]]:
                graded = judge(query, [by_source[item] for item in missing[query["id"]]], api_key)
                judgments.setdefault(query["id"], {}).update(graded)
                args.fixture.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(f"graded {query['id']}: {len(graded)} listings", flush=True)
        missing = {key: [] for key in missing}
    if any(missing.values()):
        parser.exit(1, f"{sum(map(len, missing.values()))} pooled listings have no grade. Run with --grade.\n")

    print(f"{len(fixture['queries'])} queries, {sum(map(len, judgments.values()))} judgments\n")
    print("| Method | NDCG@10 | P@5 (grade >= 2) |\n| --- | ---: | ---: |")
    per_slice: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for name in rankers:
        scores, precisions = [], []
        for query in fixture["queries"]:
            grades = judgments[query["id"]]
            value = ndcg(rankings[query["id"]][name], grades)
            if value is not None:
                scores.append(value)
                per_slice[query["slice"]][name].append(value)
            precisions.append(precision(rankings[query["id"]][name], grades))
        print(f"| {name} | {mean(scores):.3f} | {mean(precisions):.3f} |")
    print("\n| Slice | " + " | ".join(rankers) + " |\n| --- |" + " ---: |" * len(rankers))
    for label, values in per_slice.items():
        print(f"| {label} | " + " | ".join(f"{mean(values[name]):.3f}" for name in rankers) + " |")
    print()
    for name, values in TIMINGS.items():
        print(f"{name} scoring time for {RERANK_DEPTH} listings: p50 {median(values):.0f} ms, "
              f"max {max(values):.0f} ms")
    for name in list(rankers)[1:]:
        print(f"\nLargest NDCG@10 changes, {name} vs Hybrid:")
        changes = sorted(((ndcg(rankings[q["id"]][name], judgments[q["id"]]) or 0)
                          - (ndcg(rankings[q["id"]]["Hybrid"], judgments[q["id"]]) or 0), q["q"])
                         for q in fixture["queries"])
        for delta, query in changes[:3] + changes[-4:]:
            print(f"  {delta:+.3f}  {query}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
