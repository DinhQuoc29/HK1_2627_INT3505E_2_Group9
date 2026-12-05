# Buyer search evaluation dataset v1

[catalog.csv](catalog.csv) freezes the 598 active listings visible to the catalog query in the local development PostgreSQL database. One read-only export captured the rows in product-ID order. It includes out-of-stock listings, the stored normalized name, category and parent fields, catalog filter values, creation time, and the popularity score used to break relevance ties. A blank popularity score represents a missing value. The export contains 476 books and 122 other listings. Treat this directory as a fixed version and put future exports in a new version.

The SHA-256 digest of the original CSV bytes is `1140b00384a3034317c92366d6ea4d8d692cb1f7e88fecb636acea3af03175a1`.

[queries.jsonl](queries.jsonl) contains 18 authored, unfiltered query cases. Each line records the shopper's intended meaning, query type, and initial relevance judgments keyed by catalog product ID. Cases include model and book lookups, accented and unaccented input, descriptive requests, and three requests for goods absent from this snapshot. Many listing titles are English while these queries are Vietnamese. Queries q01 and q02 deliberately express the same intent to test accent handling.

| Grade | Meaning |
| --- | --- |
| 3 | Satisfies the stated intent |
| 2 | Useful substitute with a difference in form or specificity |
| 1 | Marginally useful alternative |
| 0 | Irrelevant |

These starter judgments were assigned by the assistant from catalog metadata. For exact-item accuracy, use the grade-3 product ID on single-target lookup cases. A `no_match` case has no relevant listing and an empty judgment list. For other cases, omitted IDs are unjudged. Before calculating comparative NDCG@10 or Success@10, pool the systems' top ten for each query and have a reviewer grade any unjudged pairs without seeing their source or rank. Evaluate no-match behavior separately. The small authored set is suitable for an initial comparison; it does not estimate the distribution of real shopper queries.
## Fresh-query validation

[queries-v2.jsonl](queries-v2.jsonl) contains 40 new, assistant-authored test cases on the same catalog: 20 descriptive requests, 12 specific-item lookups, and eight requests for absent goods. The queries and intended targets were fixed before retrieval. [queries-dev.jsonl](queries-dev.jsonl) contains 12 additional cases, balanced between answerable and absent requests, used only for selecting a rejection threshold.

[judgments-v2.jsonl](judgments-v2.jsonl) records 697 query–product grades. The review covered the union of all three methods' top ten and the predeclared targets. The assistant reviewed pooled candidates alphabetically without seeing their method or rank. Grades follow the 0–3 rubric below. These are authored shopping scenarios and assistant assessments, without independent human review.

[e5-queries-v2.npz](e5-queries-v2.npz) stores the 40 test and 12 development query IDs and unit vectors in that order. Encoding used the original Vietnamese text prefixed with `query: `, the E5 model revision recorded in the archive, attention-mask mean pooling, and L2 normalization. Re-encoding the original 18 queries on CPU gave a minimum cosine similarity above 0.99999 against the saved Colab query vectors. The [comparison notebook](../../notebooks/search-comparison.ipynb) reuses the original product vectors.
