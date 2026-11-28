# Product catalog sources and category coverage

The [demo catalog](product-catalog-demo.json) contains **598 listings across 8 of the 12 seeded product categories**. Open Library supplies 476 book records and DummyJSON supplies 122 listings across electronics, fashion, and home goods. Books account for 79.6% of the catalog.

## Data sources

### DummyJSON

DummyJSON publishes a sample product catalog for testing and prototyping. The 122 selected records supply product names, optional brands, descriptions, stock counts, and image URLs. The original product ID and category are retained for traceability. Source prices were multiplied by 25,000 and rounded to the nearest 1,000 VND to create demo prices. The catalog includes the upstream MIT license notice. The image files remain on the source CDN, and redistribution rights for those files have not been verified. [Source catalog](https://github.com/Ovi/DummyJSON/blob/master/database/products.json) · [MIT license](https://github.com/Ovi/DummyJSON/blob/master/LICENSE)

### Open Library

Open Library supplies 476 distinct book works with titles, authors, and cover IDs. Descriptions use the author names and include the first publication year when available. The 476 records came from five searches after deduplication: Vietnamese-language editions (100), science fiction (99), history (98), computer science (94), and children's fiction (85). The language search selects works with a Vietnamese edition, while the stored title and cover are work-level results and may describe another edition. Prices and stock counts are synthetic. Each row retains its Open Library work ID and links to a cover hosted by Open Library. [Search API](https://openlibrary.org/dev/docs/api/search) · [Catalog data policy](https://openlibrary.org/help/faq/using) · [Cover usage guidelines](https://openlibrary.org/dev/docs/api/covers)

The H&M competition dataset and the Tiki fashion catalog contribute zero records. H&M restricts redistribution to nonparticipants. The Tiki catalog's reuse terms remain unverified. [H&M competition rules](https://www.kaggle.com/c/h-and-m-personalized-fashion-recommendations/rules)

## Product counts by category

Counts come from the JSON catalog. Category names and slugs match the [seed migration](../apps/backend/migrations/005_seed_product_categories.sql).

| Parent category | Product category | Category slug | DummyJSON | Open Library | Total |
| --- | --- | --- | ---: | ---: | ---: |
| Điện tử | Điện thoại và phụ kiện | `dien-thoai-va-phu-kien` | 30 | 0 | 30 |
| Điện tử | Thiết bị âm thanh | `thiet-bi-am-thanh` | 0 | 0 | 0 |
| Điện tử | Máy tính và phụ kiện | `may-tinh-va-phu-kien` | 8 | 0 | 8 |
| Thời trang | Quần áo | `quan-ao` | 15 | 0 | 15 |
| Thời trang | Giày dép | `giay-dep` | 10 | 0 | 10 |
| Thời trang | Túi và phụ kiện | `tui-va-phu-kien` | 24 | 0 | 24 |
| Nhà cửa và đời sống | Đồ dùng nhà bếp | `do-dung-nha-bep` | 30 | 0 | 30 |
| Nhà cửa và đời sống | Trang trí nhà cửa | `trang-tri-nha-cua` | 5 | 0 | 5 |
| Nhà cửa và đời sống | Đồ gia dụng | `do-gia-dung` | 0 | 0 | 0 |
| Sách và văn phòng phẩm | Sách | `sach` | 0 | 476 | 476 |
| Sách và văn phòng phẩm | Dụng cụ học tập | `dung-cu-hoc-tap` | 0 | 0 | 0 |
| Sách và văn phòng phẩm | Văn phòng phẩm | `van-phong-pham` | 0 | 0 | 0 |
| **Total** | | | **122** | **476** | **598** |

## Database mapping

Each listing maps its name, brand, description, and VND price to `products`, its quantity to `inventories`, and each image URL to an ordered `product_images` row. An import must resolve each category slug to a seeded category UUID, assign the listing to a shop, and generate the product ID and normalized name through the application's usual product creation logic. The combination of `source` and `source_id` identifies each record in the JSON.

All 598 records passed the backend's product input validation using a placeholder category UUID, and every category slug matched the seed migration.

## Load the catalog into Docker

Run these commands from the repository root against a local development database with migrations through `005` applied. A fresh Compose database applies those migrations on startup.

```sh
docker compose up -d --wait db
docker compose cp docs/product-catalog-demo.json db:/tmp/ecommerce-product-catalog-demo.json
docker compose cp apps/backend/seeds/006_demo_product_catalog.sql db:/tmp/006_demo_product_catalog.sql
docker compose exec -T db sh -c 'exec psql -X -v ON_ERROR_STOP=1 -U $POSTGRES_USER -d $POSTGRES_DB -f /tmp/006_demo_product_catalog.sql'
```

The seed runs in one transaction and creates a demo shop for each top-level category. Its seller accounts have no passwords. Stable product IDs derived from the source and source ID make reruns safe and preserve any edits or stock changes made after the first import.
