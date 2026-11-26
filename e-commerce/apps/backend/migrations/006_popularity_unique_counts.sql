-- Popular: đếm số người khác nhau cho click và add-to-cart theo ngày.
-- Lý do: công thức điểm dùng click/add-to-cart thô thì một phiên bấm lặp vài trăm lần đủ đẩy sản phẩm lên top
-- (đã tái hiện bằng scripts/simulate_activity.py). Cột thô (click_count, add_to_cart_count) giữ nguyên để báo cáo.
-- Chạy được nhiều lần (idempotent). DB đang chạy từ trước:
--   docker exec -i ecommerce-db psql -U ecommerce -d ecommerce < apps/backend/migrations/006_popularity_unique_counts.sql

BEGIN;

ALTER TABLE product_daily_stats ADD COLUMN IF NOT EXISTS unique_clickers INTEGER NOT NULL DEFAULT 0;
ALTER TABLE product_daily_stats ADD COLUMN IF NOT EXISTS unique_cart_adders INTEGER NOT NULL DEFAULT 0;
ALTER TABLE product_daily_stats DROP CONSTRAINT IF EXISTS ck_product_daily_stats_unique_nonneg;
ALTER TABLE product_daily_stats ADD CONSTRAINT ck_product_daily_stats_unique_nonneg
    CHECK (unique_clickers >= 0 AND unique_cart_adders >= 0);

-- Job lọc đơn hợp lệ theo ngày thanh toán (index ngày thống kê và điểm đã có ở 001).
CREATE INDEX IF NOT EXISTS ix_orders_paid_at ON orders (paid_at) WHERE paid_at IS NOT NULL;

COMMIT;
