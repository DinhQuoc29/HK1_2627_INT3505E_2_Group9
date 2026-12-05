"""Compare four offline rankers on the English Amazon catalog with NumPy."""

import argparse
from collections import Counter, defaultdict
import csv
import math
from pathlib import Path
import re
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
CATALOG = ROOT / "ai/search-ranking/data/amazon-catalog-en"
BENCHMARK = CATALOG / "benchmark-v1"
sys.path.insert(0, str(ROOT / "apps/backend/src"))
from catalog.text import normalize_name

FIELDS = ("name", "brand", "category", "parent_category", "description")
RANKERS = ("rules", "bm25", "semantic", "hybrid")
WEIGHTS = tuple(i / 10 for i in range(1, 10))
DISCOUNTS = 1 / np.log2(np.arange(2, 12))


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def load_vectors(products, queries):
    with np.load(CATALOG / "amazon-3000-e5-small-v2.npz", allow_pickle=False) as catalog:
        with np.load(BENCHMARK / "query-vectors.npz", allow_pickle=False) as query:
            if (
                catalog["model_id"].item() != query["model_id"].item()
                or catalog["product_ids"].tolist() != [p["product_id"] for p in products]
                or query["query_ids"].tolist() != [q["query_id"] for q in queries]
                or query["query_texts"].tolist() != [q["query"] for q in queries]
            ):
                raise ValueError("Embedding archives must match the catalog, queries, and model.")
            product_vectors, query_vectors = catalog["product_vectors"], query["query_vectors"]
    for vectors, expected_count in ((product_vectors, len(products)), (query_vectors, len(queries))):
        if vectors.shape != (expected_count, 384) or not np.allclose(
            np.linalg.norm(vectors, axis=1), 1, atol=1e-5
        ):
            raise ValueError("Expected unit vectors with 384 dimensions.")
    return query_vectors @ product_vectors.T


def rule_hits(text, normalized):
    terms = normalize_name(text).split()
    phrase = " ".join(terms)
    hits = []
    for index, fields in enumerate(normalized):
        if not all(any(term in field for field in fields) for term in terms):
            continue
        name = " ".join(fields[0].split())
        if name == phrase:
            tier = 0
        elif phrase in name:
            tier = 1
        elif all(any(term in field for field in fields[:-1]) for term in terms):
            tier = 2
        else:
            tier = 3
        hits.append((tier, index))
    return [index for _, index in sorted(hits)[:10]]


def bm25_scores(normalized, queries):
    postings = defaultdict(list)
    lengths = []
    for index, fields in enumerate(normalized):
        counts = Counter(re.findall(r"\w+", " ".join(fields)))
        lengths.append(counts.total())
        for token, count in counts.items():
            postings[token].append((index, count))
    length_norm = 1.2 * (0.25 + 0.75 * np.array(lengths) / np.mean(lengths))
    scores = np.zeros((len(queries), len(normalized)))
    for query_index, query in enumerate(queries):
        for token in sorted(set(re.findall(r"\w+", normalize_name(query["query"])))):
            matches = postings.get(token, ())
            idf = math.log1p((len(normalized) - len(matches) + 0.5) / (len(matches) + 0.5))
            for index, count in matches:
                scores[query_index, index] += idf * count * 2.2 / (count + length_norm[index])
    return scores


def top_scores(scores, positive_only=False):
    order = np.argsort(-scores, kind="stable")
    return [int(i) for i in order[:10] if not positive_only or scores[i] > 0]


def rescale(scores):
    span = np.ptp(scores)
    return (scores - scores.min()) / span if span else np.zeros_like(scores)


def pattern(expression):
    return re.compile(r"(?<!\w)(?:" + expression + r")(?!\w)", re.IGNORECASE)


def criteria_grades(query, products):
    """Apply the authored intent criteria without rank or system information."""
    if query["type"] == "exact":
        return {i: 2 for i, p in enumerate(products) if p["source_id"] == query["target_source_id"]}
    titles = pattern(query["title_pattern"])
    excluded = pattern(query["exclude_title"]) if query["exclude_title"] else None
    if query["type"] == "no_match":
        conflicts = [p["name"] for p in products if titles.search(p["name"])
                     and not (excluded and excluded.search(p["name"]))]
        if conflicts:
            raise ValueError(f"{query['query_id']} has possible matching listings: {conflicts}")
        return {}
    requirements = [(part.startswith("title:"), pattern(part.removeprefix("title:")))
                    for part in query["required_features"].split("&") if part]
    grades = {}
    for i, product in enumerate(products):
        name = product["name"]
        if product["category"] != query["category"] or not titles.search(name):
            continue
        if excluded and excluded.search(name):
            continue
        text = " ".join((name, product["description"]))
        matched = sum(bool(requirement.search(name if title_only else text))
                      for title_only, requirement in requirements)
        if matched == len(requirements):
            grades[i] = 2
        elif len(requirements) > 1 and matched == len(requirements) - 1:
            grades[i] = 1
    return grades


def ndcg(hits, grades):
    ideal = sorted(grades.values(), reverse=True)[:10]
    best = np.dot(ideal, DISCOUNTS[:len(ideal)])
    if best == 0:
        return 0.0
    return float(np.dot([grades[i] for i in hits], DISCOUNTS[:len(hits)]) / best)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-labels", action="store_true", help="Regenerate provisional criteria-based labels.")
    args = parser.parse_args()
    products = read_csv(CATALOG / "catalog.csv")
    queries = read_csv(BENCHMARK / "queries.csv")
    semantic = load_vectors(products, queries)
    # Apply the storefront's product-ID tie break. The snapshot has no popularity scores.
    order = sorted(range(len(products)), key=lambda i: products[i]["product_id"])
    products = [products[i] for i in order]
    semantic = semantic[:, order]
    normalized = [tuple(normalize_name(p[field]) for field in FIELDS) for p in products]
    bm25 = bm25_scores(normalized, queries)
    fixed = []
    hybrids = []
    for query, lexical, dense in zip(queries, bm25, semantic, strict=True):
        fixed.append((rule_hits(query["query"], normalized), top_scores(lexical, True), top_scores(dense)))
        lexical, dense = rescale(lexical), rescale(dense)
        hybrids.append({weight: top_scores(weight * lexical + (1 - weight) * dense) for weight in WEIGHTS})

    if args.refresh_labels:
        criteria = [criteria_grades(query, products) for query in queries]
        for query, grades in zip(queries, criteria, strict=True):
            if query["type"] != "no_match" and 2 not in grades.values():
                raise ValueError(f"No exact relevance grade for {query['query_id']}: {query['query']}")
        labels = []
        for query, grades, methods, choices in zip(queries, criteria, fixed, hybrids, strict=True):
            # Pool all prespecified hybrid weights so later tuning cannot change the labels.
            pool = set(grades).union(*methods, *choices.values())
            labels.extend((query["query_id"], products[i]["product_id"], grades.get(i, 0)) for i in sorted(pool))
        write_csv(BENCHMARK / "labels.csv", ("query_id", "product_id", "label"), labels)

    index = {p["product_id"]: i for i, p in enumerate(products)}
    labels = defaultdict(dict)
    for row in read_csv(BENCHMARK / "labels.csv"):
        labels[row["query_id"]][index[row["product_id"]]] = int(row["label"])
    dev = [i for i, q in enumerate(queries) if q["split"] == "dev" and q["type"] != "no_match"]
    sweep = {w: np.mean([ndcg(hybrids[i][w], labels[queries[i]["query_id"]]) for i in dev]) for w in WEIGHTS}
    weight = max(WEIGHTS, key=sweep.__getitem__)
    print("Development nDCG@10 by BM25 weight:", {w: round(float(v), 4) for w, v in sweep.items()})
    print(f"Selected hybrid: {weight:.0%} BM25 / {1 - weight:.0%} E5")

    results = []
    for query, methods, choices in zip(queries, fixed, hybrids, strict=True):
        grades = labels[query["query_id"]]
        for ranker, hits in zip(RANKERS, (*methods, choices[weight]), strict=True):
            answerable = query["type"] != "no_match"
            results.append((
                query["query_id"], query["split"], query["type"], ranker,
                f"{ndcg(hits, grades):.9f}" if answerable else "",
                int(bool(hits)),
                int(bool(hits) and grades[hits[0]] == 2) if query["type"] == "exact" else "",
                " ".join(products[i]["product_id"] for i in hits),
            ))
    write_csv(BENCHMARK / "results.csv",
              ("query_id", "split", "type", "ranker", "ndcg_at_10", "returned_results",
               "exact_at_1", "top_product_ids"), results)

    rng = np.random.default_rng(42)
    test = {ranker: [r for r in results if r[1] == "test" and r[3] == ranker] for ranker in RANKERS}
    test_scores = {ranker: np.array([float(r[4]) for r in rows if r[4]])
                   for ranker, rows in test.items()}
    baseline = test_scores["rules"]
    samples = rng.integers(0, len(baseline), size=(10_000, len(baseline)))
    for ranker, rows in test.items():
        scores = test_scores[ranker]
        delta = scores - baseline
        ci = np.quantile(delta[samples].mean(axis=1), [0.025, 0.975])
        slices = {kind: round(float(np.mean([float(r[4]) for r in rows if r[2] == kind])), 4)
                  for kind in ("exact", "broad", "descriptive")}
        print(f"{ranker}: nDCG={scores.mean():.4f}, {slices}, delta={delta.mean():+.4f} "
              f"[{ci[0]:+.4f}, {ci[1]:+.4f}], exact@1={sum(r[6] for r in rows if r[2] == 'exact')}/25, "
              f"no-match returned={sum(r[5] for r in rows if r[2] == 'no_match')}/15, "
              f"answerable returned nothing={sum(not r[5] for r in rows if r[4])}/85")
    gain = test_scores["hybrid"] - test_scores["semantic"]
    low, high = np.quantile(gain[samples].mean(axis=1), [0.025, 0.975])
    print(f"Hybrid vs semantic: {gain.mean():+.4f} [{low:+.4f}, {high:+.4f}]")


if __name__ == "__main__":
    main()
