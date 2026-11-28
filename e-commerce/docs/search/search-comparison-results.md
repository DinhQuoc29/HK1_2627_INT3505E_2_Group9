# Search comparison on catalog snapshot v1

The four rankers ran on 598 active listings and 18 authored, unfiltered Vietnamese queries. Scores use the frozen starter judgments. [Executed notebook](../../ml/search-ranking/notebooks/search-comparison.ipynb) · [Frozen dataset](../../ml/search-ranking/data/dataset-v1/README.md)

| Metric | Current rules | BM25 | E5 | BM25 + E5 |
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

On the mug-stand query, E5 ranked the book *Restore me* first. Fusion ranked *Bamboo Spatula* first. The intended listing was *Mug Tree Stand*. Per-query first hits for all four methods appear in the last notebook cell.

E5 and fusion always returned candidates because the semantic search used no similarity cutoff. [Semantic and hybrid methods](semantic-search.md) · [BM25 method](bm25-search.md) · [Current search rules](rule-based-search.md)

## Evaluation limits

The starter judgments cover selected products. The notebook temporarily scores unjudged hits as zero, making NDCG@10 and Success@10 provisional. Pool all four systems' top ten for each query and grade the missing query–product pairs without showing rank or source before making a rollout decision. The small query set and book-heavy catalog also limit how well these figures predict shopper outcomes.
