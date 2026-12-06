# Techniques to test for recommendation and personalization

Start with submitted search. We can compare BM25 and semantic retrieval on our own listings using judged queries, before we have enough shopper history to evaluate homepage personalization. The techniques below are proposals for the six storefront features. The trials describe how to measure their value on our catalog. [Feature list](features.md) · [Reference repositories and reported results](references.md)

## Techniques from the five references

| Reference | Technique demonstrated | Proposed use in our system |
| --- | --- | --- |
| [Qdrant Shopping](https://github.com/qdrant-labs/demo-ecommerce-search) | Retrieves products independently with BM25 and text embeddings, then combines their ranks. On product pages it retrieves text and image neighbors separately. | Use hybrid retrieval for submitted queries. Reuse the text embeddings for shopper profiles and combine text and image ranks for similar products. |
| [Vespa Commerce Product Ranking](https://github.com/vespa-engine/sample-apps/tree/master/commerce-product-ranking) | Evaluates keyword, neural, and learned rankers using graded query–product judgments. | Label exact matches, substitutes, complements, and irrelevant products. Use those judgments to compare retrieval methods and later evaluate a learned reranker if we collect enough labels. |
| [H&M Fashion Recommender](https://github.com/bekhkamolov/hm-recsys) | Pools candidates from popularity, repeat purchases, co-purchases, and collaborative filtering. A learned ranker orders them. Evaluation uses purchases from a later week. | Start with popularity and candidates from the shopper's interest vector. Test whether co-purchases add relevant candidates once we have enough order history. |
| [AWS Retail Hyper-Personalization](https://github.com/aws-solutions-library-samples/guidance-for-retail-hyper-personalization-on-aws) | Connects storefront events to recommendation requests and looks up product details for ranked IDs. | Update profiles from permitted events. Before displaying ranked listings, check current availability, price, and any shopper budget against our catalog. |
| [Algolia React Storefront](https://github.com/algolia/algolia-ct-react-boilerplate) | Debounces search input, displays query suggestions, and presents trending, related, and frequently bought-together products in distinct storefront placements. | Use a debounced phrase dropdown for search. On the product page, judge similar items as alternatives a shopper could choose in place of the open listing. |

## How the techniques fit our features

**Submitted search.** Index title, brand, and category for BM25. The search worker builds shared MiniLM text embeddings from title, assigned category name, brand, and a cleaned description. Encode queries with the same model. Apply catalog filters to both retrieval paths and merge their ranks using reciprocal rank fusion.

**Empty search bar and search previews.** Match catalog phrase embeddings to the shopper's interest vector for a display-only hint. Show popular products separately. While the shopper types, preview products and categories for the current input after a pause.

**Popular and Recommended.** Popular ranks eligible products by recent activity. Recommended ranks by similarity to a weighted average of product text vectors from signed-in activity. A successful checkout supplies a purchase signal, and cancellation removes the affected order's signal. Guests and shoppers with insufficient activity can open Popular from Recommended. The agreed thresholds and ranking rules are in the [feature decisions](features.md).

**Similar products.** Reuse the search worker's text vector and encode the primary photo with `Qdrant/clip-ViT-B-32-vision`. Fuse the two rankings at 70% text and 30% image. Use the available ranking if one reference vector is missing. Exclude the viewed listing and known incompatible products.

## Proposed trials

| Feature | Comparison | What to measure |
| --- | --- | --- |
| Submitted search | Run the rule-based baseline, BM25, MiniLM, and hybrid retrieval on the same held-out queries. Pool their candidates for relevance labeling. | Report NDCG@5. Inspect exact model numbers, descriptive queries, and queries with no suitable match separately. |
| Homepage | Compare Popular and Recommended on the same held-out purchases. Build profiles and popularity counts using only events before the cutoff. | Measure how often a later purchase appears in the first 12 products and report results by amount of usable history. |
| Product page | Compare text-only and fused rankings and exercise the fallback with an unavailable image embedding. | Review the top five alternatives for relevance and compatibility. Record where visual similarity improves or worsens the ranking. |
| Search field and previews | Evaluate personalized hints against known interest profiles and replay prefixes from held-out searches. | Judge hint relevance. Measure product and category relevance and response latency for previews. |
