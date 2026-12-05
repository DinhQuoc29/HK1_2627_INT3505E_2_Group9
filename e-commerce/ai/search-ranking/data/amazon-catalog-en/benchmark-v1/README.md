# English product search benchmark

All four rankers searched the same [3,000-product catalog](../catalog.csv). The benchmark has 100 held-out English queries and 24 development queries. The held-out set includes 25 exact lookups, 25 broad searches, 35 descriptive searches, and 15 searches for products absent from the catalog.

## Test results

| Metric | Rules | BM25 | English E5 | Hybrid |
| --- | ---: | ---: | ---: | ---: |
| nDCG@10, 85 answerable queries | 0.497 | 0.815 | 0.853 | **0.863** |
| nDCG@10, 25 broad searches | 0.539 | 0.679 | 0.791 | **0.807** |
| nDCG@10, 35 descriptive searches | 0.108 | 0.780 | 0.792 | **0.806** |
| Exact target at rank 1 | 25/25 | 25/25 | 25/25 | 25/25 |
| No-match queries returning results | **0/15** | 15/15 | 15/15 | 15/15 |
| Answerable queries returning nothing | 28/85 | **0/85** | **0/85** | **0/85** |

The development set selected **20% BM25 and 80% E5**, with nDCG@10 of 0.929 over its 18 answerable queries. On the test set, hybrid gained 0.366 over rules, with a paired 95% bootstrap interval of [0.284, 0.449]. Its gain over semantic search was 0.010, with an interval of [−0.006, 0.026]. The intervals resample test queries and reflect variation within this query set.

For `waterproof walking shoes`, all four ranked the Mountain Warehouse waterproof walking shoes first. BM25 ranked two slipper listings next. The hybrid returned two waterproof hiking boots next, which received partial credit. The query scored 0.418 for rules, 0.553 for BM25, 0.601 for E5, and 0.619 for hybrid. [Per-query runs](results.csv)

## Inputs and judgments

- [queries.csv](queries.csv) records the split, intent type, query, and assistant-authored relevance criteria. Exact lookups name an Amazon source ID. Broad and descriptive criteria look for the product type, required feature evidence, and title exclusions. A `title:` prefix restricts an individual feature check to the title.
- [labels.csv](labels.csv) follows the query–product–judgment structure of WANDS. Grade 2 means exact, 1 means partial, and 0 means irrelevant under the written criteria. The pool includes the top 10 from each ranker and each prespecified hybrid weight, plus all listings that meet the criteria on a scan of the catalog. It contains 2,602 judgments, including 2,123 on the test set. Unlisted pairs are unjudged. The no-match cases were checked against catalog titles, with accessory mentions excluded where applicable. [Wayfair WANDS](https://github.com/wayfair/WANDS)
- [query-vectors.npz](query-vectors.npz) stores 124 normalized query vectors made with `intfloat/e5-small-v2` revision `ffb93f3bd4047442299a41ebb6fa998a38507c52` and the `query: ` prefix. Re-encoding 15 sampled product passages with this revision agreed with the saved Colab vectors at cosine similarity above 0.9999. [Product vectors](../amazon-3000-e5-small-v2.npz)

The judgments are provisional. They were generated from the written criteria with targeted spot checks. They have no independent human review, and category restrictions, keyword evidence in descriptions, and incomplete product attributes can affect the grades. Exact lookups were authored around known catalog products. The results measure offline relevance on these queries.

## Reproduce the comparison

From the e-commerce directory, run with Python 3.11 or later and NumPy.

```sh
python ai/search-ranking/evaluation/compare_english_catalog.py
```

The script reads the frozen labels and vectors and writes [results.csv](results.csv), including the ranked product IDs for every query and system. Pass `--refresh-labels` only to regenerate the provisional labels from the criteria.

Rules reproduce the storefront's four match tiers offline. The CSV lacks popularity scores, so ties use ascending product ID. BM25 uses k1 = 1.2 and b = 0.75 across the five searchable fields and keeps positive scores. Semantic search uses cosine similarity. Hybrid min-max scales each score list per query and blends the two scores. The nine tested BM25 weights range from 0.1 to 0.9. No rejection threshold was applied. The ranking metric uses linear gains of 2, 1, and 0 discounted by log₂(rank + 1).
