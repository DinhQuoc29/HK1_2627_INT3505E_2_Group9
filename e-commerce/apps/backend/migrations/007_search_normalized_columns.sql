-- Tìm kiếm: lưu sẵn thương hiệu/mô tả đã chuẩn hóa (chữ thường, bỏ dấu, đ -> d) và đánh chỉ mục trigram.
-- Lý do (kiểm thử tải, docs/Performance_Report.md): bộ xếp hạng theo luật chuẩn hóa mô tả của MỌI sản phẩm ở mỗi
-- request (~47 ms CPU/truy vấn với 1.8k sản phẩm, tăng tuyến tính theo catalog). Cột GENERATED ... STORED được
-- Postgres tự cập nhật khi seller sửa sản phẩm, nên không cần đổi code ghi. Chạy lại được (idempotent).
BEGIN;

CREATE EXTENSION IF NOT EXISTS pg_trgm;

ALTER TABLE products ADD COLUMN IF NOT EXISTS brand_normalized TEXT
    GENERATED ALWAYS AS (replace(regexp_replace(normalize(lower(brand), NFD), U&'[\0300-\036F]', '', 'g'), 'đ', 'd')) STORED;
ALTER TABLE products ADD COLUMN IF NOT EXISTS description_normalized TEXT
    GENERATED ALWAYS AS (replace(regexp_replace(normalize(lower(description), NFD), U&'[\0300-\036F]', '', 'g'), 'đ', 'd')) STORED;

ALTER TABLE categories ADD COLUMN IF NOT EXISTS name_normalized TEXT
    GENERATED ALWAYS AS (replace(regexp_replace(normalize(lower(name), NFD), U&'[\0300-\036F]', '', 'g'), 'đ', 'd')) STORED;

CREATE INDEX IF NOT EXISTS ix_products_name_trgm ON products USING gin (name_normalized gin_trgm_ops);
CREATE INDEX IF NOT EXISTS ix_products_description_trgm ON products USING gin (description_normalized gin_trgm_ops);
CREATE INDEX IF NOT EXISTS ix_products_active_created ON products (created_at DESC, id DESC) WHERE status = 'active';

COMMIT;
