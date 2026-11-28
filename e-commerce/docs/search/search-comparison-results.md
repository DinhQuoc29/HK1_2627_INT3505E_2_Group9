# Search comparison on catalog snapshot v1

BM25 ranked the intended product first on **8 of 8 known-item queries**, up from **3 of 8** with the current rules. It also returned unrelated products on **2 of 3 no-match queries**. These results come from an offline comparison on 598 active listings and 18 authored, unfiltered Vietnamese queries. [Executed notebook](../../ml/search-ranking/notebooks/search-comparison.ipynb) · [Frozen dataset and judgments](../../ml/search-ranking/data/dataset-v1/README.md)

| Metric | Current rules | BM25 | How to read it |
| --- | ---: | ---: | --- |
| NDCG@10 | 0.200 | 0.594 | Average across the 15 answerable queries. Higher scores reward more relevant products appearing earlier. |
| Success@10 | 3/15 | 9/15 | Answerable queries with at least one product graded 2 or 3 in the first ten hits. |
| Exact Top-1 | 3/8 | 8/8 | Known-item queries whose first hit was the intended product. The accented and unaccented S10 queries count separately. |
| False results | 0/3 | 2/3 | No-match queries that returned any product. Lower is better. |

## Where the rankings changed

| Shopper query | Current rules, first hit | BM25, first hit | Interpretation |
| --- | --- | --- | --- |
| `ốp lưng iPhone 12 MagSafe màu mận` | No hits | iPhone 12 Silicone Case with MagSafe Plum | Shared model and accessory terms surfaced the intended case despite the mixed-language wording. |
| `chảo wok thép carbon` | No hits | Carbon Steel Wok | Partial keyword overlap recovered a relevant descriptive match. |
| `cây treo cốc trong bếp` | No hits | Bamboo Spatula | The shopper wanted a mug stand. A kitchen-related first hit missed the intended use. |
| `máy in 3D dùng sợi nhựa` | No hits | Lenovo Yoga 920 | The catalog contains no filament printer. Returning a laptop was a false result. |

## Interpretation

The evidence favors testing BM25 further for known-item lookup. It also identifies a failure to address before using it as the storefront default: any positive token match can surface a product even when the catalog has nothing suitable. Both rankers used the same snapshot and searchable fields. Their token matching and eligibility rules differ as well as their ordering, so the observed gains reflect the whole retrieval method. [BM25 implementation notes](bm25-search.md) · [Current search rules](rule-based-search.md)

The starter judgments cover selected products. The notebook temporarily scores unjudged hits as zero, making NDCG@10 and Success@10 provisional. Pool both systems' top ten for each query and grade the missing query–product pairs without showing rank or source before making a rollout decision. The small query set and book-heavy catalog also limit how well these figures predict shopper outcomes.
