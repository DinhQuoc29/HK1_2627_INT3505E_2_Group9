# BM25 product search

The search comparison notebook implements BM25 as an offline keyword ranker. For a query such as `chảo wok thép carbon`, the listing *Carbon Steel Wok* can qualify through the words `wok` and `carbon`. BM25 needs only one matching token to return a listing. The storefront uses its normalized score as 10% of the weighted search score. [Notebook implementation](../../ml/search-ranking/notebooks/search-comparison.ipynb) · [Current storefront search](semantic-search.md)

## How the notebook ranks products

1. **Build one text document per listing.** Combine the normalized product name, brand, category, parent category, and description. All five fields carry equal weight.
2. **Normalize and tokenize.** Lowercase text, fold Vietnamese accents, map `đ` to `d`, and extract word tokens. For example, `điện thoại` becomes `dien` and `thoai`. The notebook considers each distinct query token once.
3. **Score matching tokens.** A token found in fewer catalog listings contributes more. Repeating a token within a listing increases its contribution with diminishing returns. Document length is measured against the catalog average so long descriptions have less advantage. The experiment uses the standard BM25 parameters `k1 = 1.2` for term-frequency saturation and `b = 0.75` for length normalization.
4. **Return up to ten hits.** Keep positive scores and sort by descending BM25 score. Break ties by descending popularity, with missing values last, then ascending product ID. A query with no matching tokens returns an empty list.

## What to expect

Distinctive brand names and model numbers can retrieve products even when some query words are absent from the listing. The same rule can admit irrelevant products through a single shared word. Accent folding helps with spelling variants; Vietnamese-to-English vocabulary differences still affect retrieval. The experiment measures both relevant hits and false results on queries for products absent from the catalog. [Comparison results](search-comparison-results.md)
