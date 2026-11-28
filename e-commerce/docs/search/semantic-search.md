# Semantic and hybrid catalog search

The experiment uses multilingual E5 to retrieve listings for Vietnamese queries against a catalog containing English titles and Vietnamese metadata. The Colab notebook combines each listing's name, brand, category, parent category, and description into a single passage. It preserves accents and prefixes listings with `passage: ` and shopper queries with `query: `. The encoder sees only the query text. Intent descriptions and relevance judgments are used for evaluation. [Colab notebook](../../ml/search-ranking/notebooks/colab-embed-catalog.ipynb) · [Model card](https://huggingface.co/intfloat/multilingual-e5-small)

**Semantic retrieval.** The saved archive contains 384-dimensional unit vectors and their product or query IDs. The comparison notebook verifies the model, IDs, shapes, and vector norms. For each query it scores every listing by dot product, equivalent to cosine similarity for unit vectors, and returns the ten highest scores. Equal scores retain catalog order. With no minimum similarity threshold, every query returns ten listings.

**Hybrid retrieval.** BM25 and E5 each contribute up to ten candidates. For each listing, sum `1 / (60 + rank)` across the lists where it appears, counting ranks from one. Both lists carry equal weight. Return the ten highest totals, breaking ties by ascending product ID. A listing retrieved by both methods receives two contributions.

**Reproduce the run.** Run all cells in the comparison notebook with Python and NumPy. The checked-in archive allows evaluation without downloading the encoder or running Colab again. [Embedding archive](../../ml/search-ranking/data/dataset-v1/multilingual-e5-small.npz) · [Comparison notebook](../../ml/search-ranking/notebooks/search-comparison.ipynb)
