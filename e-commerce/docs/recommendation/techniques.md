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

**Submitted search.** Index title, brand, and category for BM25. Encode each product's title and category with `sentence-transformers/all-MiniLM-L6-v2`, and encode the submitted query with the same model. Apply the selected catalog filters to both retrieval paths. Merge their results using reciprocal rank fusion, which gives a product credit for its position in each list. An exact model number can surface through BM25, while a descriptive phrase can retrieve a product whose title uses different words.

**Empty search bar and autocomplete.** Build a phrase index from catalog terms and searches that led to product engagement. When the bar is empty, suggest popular phrases and boost those matching the shopper's permitted interests. When the shopper types, restrict candidates to matching prefixes. For example, `wirel` could suggest “wireless mouse” and “wireless headphones.” Debounce requests and display results for the current prefix.

**Popular and personalized homepages.** Rank eligible products by recent popularity for shoppers with no usable history or with personalization switched off. For returning shoppers who allow personalization, average the text vectors of products they interacted with, weighting by action and recency. Retrieve nearby products and blend them with popular picks. Give personalization more influence as evidence accumulates so one incidental view has limited effect.

**Similar products.** Precompute a text vector from the title and category and an image vector from the primary photo using `Qdrant/clip-ViT-B-32-vision`. Compare text with text and image with image, then merge the ranked lists. Use the text ranking when an image is missing. Exclude the open listing and enforce known compatibility requirements when relevant, such as the phone model a case fits.

## Proposed trials

| Feature | Comparison | What to measure |
| --- | --- | --- |
| Submitted search | Run current search, BM25, MiniLM, and hybrid retrieval on the same held-out queries. Pool their candidates for relevance labeling. | NDCG@10 measures whether highly relevant products appear near the top. Inspect exact model numbers, descriptive queries, and queries with no suitable match separately. |
| Homepage | Compare popularity alone with popularity blended with the shopper vector. Build profiles and popularity counts using only events before the cutoff. | Measure how often a later purchase appears in the first 12 products. Report shoppers with no history, sparse history, and repeat activity separately. |
| Product page | Compare text-only and fused text–image rankings for the same listings, including listings without photos. | Review the top five alternatives for suitability and compatibility by category. Record cases where adding image similarity improves or worsens the ranking. |
| Search dropdown | Compare popular and personalized phrases for the empty bar. Replay prefixes from held-out searches to compare autocomplete rankings. | For the empty bar, track suggestion selections that lead to product engagement. For autocomplete, measure how often the intended phrase appears in the first five suggestions and track response latency. |
