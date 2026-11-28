# Recommendation system references

Five GitHub implementations relevant to our [recommendation goals](goals.md). The results below are reported by the project authors and reflect their own data and evaluation setups.

## 1. Qdrant Shopping

- **Implementation.** Combines BM25 keyword matches with semantic embeddings, applies catalog filters, and reranks search results with predefined shopper taste profiles. Product pages retrieve similar listings using catalog and image embeddings. [GitHub repository](https://github.com/qdrant-labs/demo-ecommerce-search)
- **Dataset.** The catalog uses the Clothing, Shoes and Jewelry product metadata from McAuley Lab's Amazon Reviews 2023 release. The demo indexes about 5.78 million products. [Product metadata](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023/blob/main/raw/meta_categories/meta_Clothing_Shoes_and_Jewelry.jsonl)
- **Reported results.** The README reports 96% precision@10 from an LLM judge across 30 search queries. It lists typical response times of 40 ms for filtered, personalized search and 10 ms for similar products. [Demo benchmarks](https://github.com/qdrant-labs/demo-ecommerce-search#what-it-is)
- **For our system.** Use the catalog similarity approach as a reference for product-page suggestions. Its search pipeline also shows how to apply shopper filters while reranking candidates.

## 2. Vespa Commerce Product Ranking

- **Implementation.** Uses keyword and neural similarity features to score query–product pairs. The sample includes baselines and notebooks for LightGBM, XGBoost, and transformer rankers. [GitHub sample](https://github.com/vespa-engine/sample-apps/tree/master/commerce-product-ranking)
- **Dataset.** Amazon's Shopping Queries Dataset (ESCI) labels query–product pairs as Exact, Substitute, Complement, or Irrelevant. It covers English, Japanese, and Spanish queries. [ESCI dataset](https://github.com/amazon-science/esci-data)
- **Reported results.** On held-out queries, the title-based neural rankers outperformed the zero-shot baselines by NDCG. LightGBM scored slightly higher than XGBoost in the reported runs, and the tree-based models gave only small gains over the bi-encoder. [Neural ranking results](https://blog.vespa.ai/improving-product-search-with-ltr-part-two/#results) · [Tree-based ranking results](https://blog.vespa.ai/improving-product-search-with-ltr-part-three/#ranking-evaluation)
- **For our system.** Follow its evaluation setup for search. Score our rule-based baseline and ML reranker on the same held-out queries and candidate listings.

## 3. H&M Fashion Recommender

- **Implementation.** Generates candidates using repeat purchases, co-purchases, collaborative filtering with ALS, and popularity. LightGBM LambdaRank reorders the candidates, and the FastAPI service returns popular items for unknown shoppers. [GitHub repository](https://github.com/bekhkamolov/hm-recsys)
- **Dataset.** Uses a sample of the H&M Personalized Fashion Recommendations competition dataset for training and evaluation. The hosted demo uses synthetic data. [H&M dataset](https://www.kaggle.com/competitions/h-and-m-personalized-fashion-recommendations/data) · [Project evaluation and demo](https://github.com/bekhkamolov/hm-recsys#hm-recsys)
- **Reported results.** On a held-out week with 6,972 shoppers who made a purchase, the ranker achieved 0.0306 MAP@12, compared with 0.0267 for repeat purchases plus popularity and 0.0112 for popularity alone. Popularity performed better for shoppers with no purchase history in the evaluation window. [Project results](https://github.com/bekhkamolov/hm-recsys#hm-recsys)
- **For our system.** Use its time-based split to test homepage recommendations against a popularity baseline. Measure performance for shoppers with and without usable history.

## 4. AWS Retail Hyper-Personalization

- **Implementation.** Sends storefront interactions to Amazon Personalize, retrieves ranked recommendations through an API, and enriches them with product data from DynamoDB. The storefront has homepage and product-page recommendations, and a Bedrock assistant performs semantic catalog search. [GitHub repository](https://github.com/aws-solutions-library-samples/guidance-for-retail-hyper-personalization-on-aws)
- **Dataset.** The repo bundles a generated retail catalog, product images, and sample training data for Amazon Personalize. [Bundled data and generation scripts](https://github.com/aws-solutions-library-samples/guidance-for-retail-hyper-personalization-on-aws/tree/main/source/data-generation)
- **Reported results.** The README documents a working storefront demo, deployment checks, and example shopping queries. It provides no recommendation-quality scores or measured uplift. [Demo walkthrough](https://github.com/aws-solutions-library-samples/guidance-for-retail-hyper-personalization-on-aws#running-the-guidance)
- **For our system.** Use the interaction-to-recommendation flow and catalog lookup as integration references. We can check live stock and budget when we look up ranked listings, and reuse the same service in the V2 assistant.

## 5. Algolia React Storefront Demo

- **Implementation.** Uses React InstantSearch for faceted product search and Algolia Personalization to adjust search ordering. Algolia Recommend supplies trending products, related products, and frequently bought together suggestions. [GitHub repository](https://github.com/algolia/algolia-ct-react-boilerplate)
- **Dataset.** The setup expects a configured Algolia index and describes generating and uploading CSVs for Recommend. The README links to setup instructions but identifies no standalone public catalog or interaction dataset for the demo. [Setup instructions](https://github.com/algolia/algolia-ct-react-boilerplate#get-started) · [Recommend configuration](https://github.com/algolia/algolia-ct-react-boilerplate#-recommend)
- **Reported results.** The project demonstrates search refinements and recommendation panels on the storefront. The README provides no measured search or recommendation quality. [Storefront structure](https://github.com/algolia/algolia-ct-react-boilerplate#-structure)
- **For our system.** Use its storefront integration as a reference for keeping query filters visible and placing related products on listing pages.
