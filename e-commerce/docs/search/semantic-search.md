# Semantic and hybrid catalog search

## Storefront behavior

Submitting a nonempty query to the products endpoint ranks the active, filtered catalog with 10% BM25 and 90% multilingual E5. At most ten listings qualify. The default order follows the fused score. An explicit price or newest sort reorders those candidates before pagination. Empty queries retain ordinary catalog browsing. The search uses no similarity cutoff, so unrelated requests can still return listings.

The API loads the pinned E5 model on the first keyword search and caches product vectors in each backend process by the text sent to the encoder. When the frozen catalog and its embedding archive are available, matching product text can reuse the Colab vectors. New or changed text is encoded on demand. Install the backend requirements and allow the first run to download the model, or set `SEARCH_E5_MODEL_PATH` to a local copy of revision `614241f622f53c4eeff9890bdc4f31cfecc418b3` of `intfloat/multilingual-e5-small`. If model loading or inference fails, the backend logs the error and uses the keyword baseline.

## Offline experiment

The experiment uses multilingual E5 to retrieve listings for Vietnamese queries against a catalog containing English titles and Vietnamese metadata. The Colab notebook combines each listing's name, brand, category, parent category, and description into a single passage. It preserves accents and prefixes listings with `passage: ` and shopper queries with `query: `. The encoder sees only the query text. Intent descriptions and relevance judgments are used for evaluation. [Colab notebook](../../ml/search-ranking/notebooks/colab-embed-catalog.ipynb) · [Model card](https://huggingface.co/intfloat/multilingual-e5-small)

**Semantic retrieval.** The saved archive contains 384-dimensional unit vectors and their product or query IDs. The comparison notebook verifies the model, IDs, shapes, and vector norms. For each query it scores every listing by dot product, equivalent to cosine similarity for unit vectors, and returns the ten highest scores. Equal scores retain catalog order. With no minimum similarity threshold, every query returns ten listings.

**Reciprocal rank fusion.** BM25 and E5 each contribute up to ten candidates. For each listing, sum `1 / (60 + rank)` across the lists where it appears, counting ranks from one. Both lists carry equal weight. Return the ten highest totals, breaking ties by ascending product ID. A listing retrieved by both methods receives two contributions.

**Weighted score fusion.** Score every product with both models, assigning zero BM25 points when no tokens match. For each query, scale each model's scores separately to the range 0–1 using the minimum and maximum across all 598 products. A constant score vector contributes zero. Rank by `w × BM25_scaled + (1 − w) × E5_scaled`, where `w` is the BM25 weight. Return the ten highest scores, retaining catalog order on ties. [Weight sweep and query-level results](search-comparison-results.md#weighted-score-fusion)

**Reproduce the run.** Run all cells in the comparison notebook with Python and NumPy. The checked-in archive allows evaluation without downloading the encoder or running Colab again. [Embedding archive](../../ml/search-ranking/data/dataset-v1/multilingual-e5-small.npz) · [Comparison notebook](../../ml/search-ranking/notebooks/search-comparison.ipynb)
