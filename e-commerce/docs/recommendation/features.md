# Recommendation and Personalization features


| Feature | How we implement it |
| --- | --- |
| Text search | Retrieve products with BM25 and MiniLM semantic search, then merge both lists using reciprocal rank fusion. |
| Empty search bar | Suggest search phrases based on permitted interactions. Show popular phrases when no history is available or personalization is off. |
| Search autocomplete | Match the typed prefix against indexed search phrases and rank completions by popularity and permitted shopper interests. |
| Popular homepage | Rank eligible products by recent popularity for new shoppers and shoppers who turn off personalization. |
| Personalized homepage | Average product text embeddings from permitted interactions, weighted by action and recency. Blend similar products with popular picks. |
| Similar products on the product page | Encode titles and categories with `sentence-transformers/all-MiniLM-L6-v2` and images with `Qdrant/clip-ViT-B-32-vision`. Merge text and image similarity rankings. |
