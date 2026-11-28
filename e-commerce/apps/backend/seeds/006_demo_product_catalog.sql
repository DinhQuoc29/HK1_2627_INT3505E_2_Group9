-- Opt-in development migration. Run after migration 005.
-- Stage docs/product-catalog-demo.json in the database container before running.
BEGIN;

CREATE TEMP TABLE demo_catalog_shops ON COMMIT DROP AS
SELECT
    category_slug,
    shop_name,
    province_code,
    'demo.catalog.' || category_slug || '@example.invalid' AS email,
    md5('ecommerce:demo-catalog:owner:' || category_slug)::uuid AS owner_id,
    md5('ecommerce:demo-catalog:shop:' || category_slug)::uuid AS shop_id
FROM (VALUES
    ('dien-tu', 'Cửa hàng Điện tử Demo', '01'),
    ('thoi-trang', 'Cửa hàng Thời trang Demo', '79'),
    ('nha-cua-va-doi-song', 'Cửa hàng Nhà cửa Demo', '48'),
    ('sach-va-van-phong-pham', 'Nhà sách Demo', '01')
) AS shops(category_slug, shop_name, province_code);

CREATE TEMP TABLE demo_catalog_products (
    id uuid PRIMARY KEY,
    shop_id uuid NOT NULL,
    category_id uuid NOT NULL,
    name varchar(255) NOT NULL,
    brand varchar(100),
    description text NOT NULL,
    price bigint NOT NULL CHECK (price > 0),
    quantity integer NOT NULL CHECK (quantity >= 0),
    images text[] NOT NULL CHECK (cardinality(images) BETWEEN 1 AND 8)
) ON COMMIT DROP;

INSERT INTO demo_catalog_products
    (id, shop_id, category_id, name, brand, description, price, quantity, images)
SELECT
    md5('ecommerce:demo-catalog:product:' || item.source || ':' || item.source_id)::uuid,
    shop.shop_id, category.id, item.name, item.brand, item.description,
    item.price, item.quantity, item.images
FROM jsonb_to_recordset(
    pg_read_file('/tmp/ecommerce-product-catalog-demo.json')::jsonb -> 'products'
) AS item(
    source text, source_id text, category_slug text, name text, brand text,
    description text, price bigint, quantity integer, images text[]
)
LEFT JOIN categories AS category ON category.slug = item.category_slug AND category.level = 2
LEFT JOIN categories AS parent ON parent.id = category.parent_id
LEFT JOIN demo_catalog_shops AS shop ON shop.category_slug = parent.slug;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM demo_catalog_products) THEN
        RAISE EXCEPTION 'The demo catalog contains no products';
    END IF;
END
$$;

-- Demo shops are visible in the catalog, with no password-enabled owner accounts.
INSERT INTO users (id, email, full_name, role)
SELECT owner_id, email, shop_name, 'seller'
FROM demo_catalog_shops
ORDER BY owner_id
ON CONFLICT (id) DO NOTHING;

INSERT INTO shops (id, owner_user_id, name, province_code)
SELECT shop_id, owner_id, shop_name, province_code
FROM demo_catalog_shops
ORDER BY shop_id
ON CONFLICT (id) DO NOTHING;

WITH inserted_products AS (
    INSERT INTO products (id, shop_id, category_id, name, name_normalized, brand, description, price)
    SELECT id, shop_id, category_id, name,
           regexp_replace(replace(normalize(lower(name), NFD), 'đ', 'd'), U&'[\0300-\036F]', '', 'g'),
           brand, description, price
    FROM demo_catalog_products
    ORDER BY id
    ON CONFLICT (id) DO NOTHING
    RETURNING id
), inserted_inventory AS (
    INSERT INTO inventories (product_id, quantity)
    SELECT product.id, product.quantity
    FROM demo_catalog_products AS product
    JOIN inserted_products USING (id)
    RETURNING product_id
), inserted_images AS (
    INSERT INTO product_images (id, product_id, url, position)
    SELECT gen_random_uuid(), product.id, image.url, (image.ordinality - 1)::smallint
    FROM demo_catalog_products AS product
    JOIN inserted_products USING (id)
    CROSS JOIN LATERAL unnest(product.images) WITH ORDINALITY AS image(url, ordinality)
    RETURNING product_id
)
SELECT (SELECT count(*) FROM inserted_products) AS products_inserted,
       (SELECT count(*) FROM inserted_inventory) AS inventory_rows_inserted,
       (SELECT count(*) FROM inserted_images) AS images_inserted;

COMMIT;
