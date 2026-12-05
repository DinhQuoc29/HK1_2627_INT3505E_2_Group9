# Search comparison on catalog snapshot v1

## Validation on 40 fresh queries

The fixed blend of **10% BM25 and 90% E5** achieved the highest NDCG@10 on the fresh set. Its advantage came from descriptive requests. All three methods ranked the intended item first on every specific-item lookup. The weights were chosen in the earlier 18-query experiment and held fixed for this comparison.

| Metric | BM25 | E5 | 10% BM25 + 90% E5 |
| --- | ---: | ---: | ---: |
| NDCG@10, 32 answerable queries | 0.549 | 0.589 | **0.648** |
| NDCG@10, 20 descriptive queries | 0.279 | 0.343 | **0.438** |
| Descriptive queries with a useful top-ten hit | 10/20 | 8/20 | **11/20** |
| Specific-item lookups correct at rank one | 12/12 | 12/12 | 12/12 |
| Absent-product queries returning any results | 7/8 | 8/8 | 8/8 |

The table uses no rejection threshold. A useful hit has a relevance grade of 2 or 3. The assistant graded 697 query–product pairs, covering the pooled top ten and the intended targets, with method and rank hidden. The queries and judgments are assistant-authored and await independent human review. [Fresh queries](../../ai/search-ranking/data/dataset-v1/queries-v2.jsonl) · [Relevance judgments](../../ai/search-ranking/data/dataset-v1/judgments-v2.jsonl) · [Executed comparison](../../ai/search-ranking/notebooks/search-comparison.ipynb)

**Returning no results.** A separate set of 12 development queries selected a minimum raw E5 cosine score of approximately 0.8453. On the fresh test set, applying that cutoff suppressed 7 of 8 absent-product searches and also suppressed 14 of 32 answerable searches. The blend remains the leading ranker in this experiment, but that cutoff would hide results for too many shoppers seeking products in the catalog. [Development queries](../../ai/search-ranking/data/dataset-v1/queries-dev.jsonl)

## Initial comparison on 18 queries

The four rankers ran on 598 active listings and 18 authored, unfiltered Vietnamese queries. Scores use the frozen starter judgments. [Executed notebook](../../ai/search-ranking/notebooks/search-comparison.ipynb) · [Frozen dataset](../../ai/search-ranking/data/dataset-v1/README.md)

| Metric | Current rules | BM25 | E5 | Reciprocal rank fusion |
| --- | ---: | ---: | ---: | ---: |
| NDCG@10 | 0.200 | 0.594 | 0.865 | 0.790 |
| Success@10 | 3/15 | 9/15 | 14/15 | 14/15 |
| Exact Top-1 | 3/8 | 8/8 | 8/8 | 8/8 |
| No-match queries returning results | 0/3 | 2/3 | 3/3 | 3/3 |

NDCG@10 measures the ordering of graded results on the 15 answerable queries. Success@10 counts queries with a grade-2 or grade-3 hit in the top ten. Exact Top-1 counts lookup queries whose first result is the intended item, including accented and unaccented variants. The final row counts any returned listing as a false result on a verified no-match query.

## Where the rankings changed

| Shopper query | Current rules, first hit | BM25, first hit | Interpretation |
| --- | --- | --- | --- |
| `ốp lưng iPhone 12 MagSafe màu mận` | No hits | iPhone 12 Silicone Case with MagSafe Plum | Shared model and accessory terms surfaced the intended case despite the mixed-language wording. |
| `chảo wok thép carbon` | No hits | Carbon Steel Wok | Partial keyword overlap recovered a relevant descriptive match. |
| `cây treo cốc trong bếp` | No hits | Bamboo Spatula | The shopper wanted a mug stand. A kitchen-related first hit missed the intended use. |
| `máy in 3D dùng sợi nhựa` | No hits | Lenovo Yoga 920 | The catalog contains no filament printer. Returning a laptop was a false result. |

On the mug-stand query, E5 ranked the book *Restore me* first. Reciprocal rank fusion ranked *Bamboo Spatula* first. The intended listing was *Mug Tree Stand*.

E5 and fusion always returned candidates because the semantic search used no similarity cutoff. [Semantic and hybrid methods](semantic-search.md) · [BM25 method](bm25-search.md) · [Current search rules](rule-based-search.md)

## Weighted score fusion

The highest observed NDCG@10 was **0.880 at 10% BM25 and 90% E5**, compared with **0.865 for E5 alone** and **0.790 for reciprocal rank fusion**. Each blend scored the full catalog using per-query min-max normalization. [Method](semantic-search.md) · [Executed weight sweep](../../ai/search-ranking/notebooks/search-comparison.ipynb)

| BM25 weight | E5 weight | NDCG@10 | Success@10 |
| ---: | ---: | ---: | ---: |
| 0% | 100% | 0.865 | 14/15 |
| 10% | 90% | 0.880 | 14/15 |
| 20% | 80% | 0.836 | 14/15 |
| 30% | 70% | 0.806 | 13/15 |
| 50% | 50% | 0.751 | 14/15 |
| 70% | 30% | 0.739 | 14/15 |

Every row ranked the intended item first on 8/8 known-item lookups. Every row also returned products for 3/3 verified no-match queries. The experiment used no rejection threshold.

### What changed at 10% BM25

Only two of the 15 answerable queries changed their NDCG@10 under the starter judgments. Both rankers found a useful product for the same 14 queries.

| Query | E5 alone | 10% BM25 + 90% E5 |
| --- | --- | --- |
| `cây treo cốc trong bếp` | *Mug Tree Stand* ranked fifth, behind the first hit, *Restore me*. | *Mug Tree Stand* moved to first. |
| `máy xay cầm tay` | *Hand Blender* ranked first and the substitute *Boxed Blender* ranked tenth. | *Lenovo Yoga 920* moved to first. *Hand Blender* ranked second and *Boxed Blender* fell outside the top ten. |

The mug-stand gain outweighed the blender loss. The 10/90 split was selected and scored on the same 18 authored queries. Its 0.015 lead should be checked on fresh descriptive queries with reviewed relevance labels.

## Limits of the initial 18-query comparison

The starter judgments cover selected products. The notebook temporarily scores unjudged hits as zero, making NDCG@10 and Success@10 provisional. Pool the evaluated methods' top ten for each query and grade the missing query–product pairs without showing rank or source before making a rollout decision. The small query set and book-heavy catalog also limit how well these figures predict shopper outcomes.
