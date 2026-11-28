# Rule-based product search baseline

The storefront uses weighted BM25 and E5 for submitted queries. The rules documented here serve as the evaluation baseline and the fallback when the encoder is unavailable. [Live ranking](semantic-search.md)

## Search bar behavior

| Shopper action | Current behavior |
| --- | --- |
| Focus the empty bar | The field shows “Bạn đang tìm kiếm sản phẩm gì?” without a suggestions dropdown. |
| Type or clear text | The field updates locally, up to 255 characters. Results change only on submission. |
| Press Enter or click the search icon | The form trims the input and navigates to `/products` with the query in `q`. On the catalog page it preserves filters and sort order. From another page it starts a fresh catalog search. Both paths reset pagination. |
| Submit an empty or whitespace-only query | The form removes `q`. The catalog lists products under any remaining filters, newest first by default. |

The catalog page passes its URL parameters to the products API. The default page size is 12. If nothing matches, the page displays “Không tìm thấy sản phẩm phù hợp” and suggests changing the keywords or filters. [Search form](../../apps/web/src/shared/layout/BuyerStoreLayout.tsx) · [Results page](../../apps/web/src/buyer/catalog/CatalogProductsPage.tsx) · [Catalog route](../../apps/backend/src/catalog/routes.py)

## Which products match

The backend lowercases the query, removes combining accents, maps `đ` to `d`, and splits on whitespace. Each term must appear as a literal substring in at least one searchable field. Terms can occur in different fields and in any order. The fields are product name, brand, category, parent category, and description. [Text normalization](../../apps/backend/src/catalog/text.py) · [Keyword matching](../../apps/backend/src/discovery/search/rule_ranker.py)

The catalog applies any selected category, price range, brand, and seller province filters alongside keyword matching. Only active products qualify. An active product with zero stock can appear in the results with `in_stock` set to false. [Catalog query](../../apps/backend/src/catalog/storefront.py)

## How matches are ordered

For a nonempty query with the default sort, the ranker assigns each matching listing to the first applicable group. For example, a search for `ao nike` produces the following order.

| Priority | Rule | Example |
| --- | --- | --- |
| 1 | The full normalized product name equals the query terms in order. | A product named “Áo Nike”. |
| 2 | All terms appear across the name, brand, category, or parent category. | A product named “Áo thể thao” with brand “Nike”. |
| 3 | At least one term matches only in the description. | A product named “Áo thể thao” with “Nike” only in its description. |

Within each group, higher popularity scores rank first, missing scores come last, and ascending product ID breaks ties. Selecting `newest`, `price-asc`, or `price-desc` overrides relevance and popularity ordering while keeping the same matches. Price ties resolve by newest creation time, then descending product ID. [Rule ranker](../../apps/backend/src/discovery/search/rule_ranker.py) · [Sort overrides](../../apps/backend/src/catalog/storefront.py)
