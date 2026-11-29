-- Dọn dữ liệu do Locust tạo (tài khoản *@loadtest.local) và hoàn lại tồn kho đã trừ.
-- docker exec -i ecommerce-db psql -U ecommerce -d ecommerce < perf/cleanup.sql
BEGIN;
CREATE TEMP TABLE lt_users ON COMMIT DROP AS SELECT id FROM users WHERE email LIKE '%@loadtest.local';
CREATE TEMP TABLE lt_orders ON COMMIT DROP AS SELECT id, checkout_id, status FROM orders WHERE buyer_id IN (SELECT id FROM lt_users);

UPDATE inventories i SET quantity = i.quantity + x.qty, updated_at = now()
  FROM (SELECT oi.product_id, sum(oi.quantity) AS qty FROM order_items oi
          JOIN lt_orders o ON o.id = oi.order_id WHERE o.status <> 'cancelled' GROUP BY oi.product_id) x
 WHERE i.product_id = x.product_id;

DELETE FROM payment_allocations WHERE order_id IN (SELECT id FROM lt_orders);
DELETE FROM payments WHERE buyer_id IN (SELECT id FROM lt_users);
DELETE FROM reviews WHERE user_id IN (SELECT id FROM lt_users);
DELETE FROM order_items WHERE order_id IN (SELECT id FROM lt_orders);
DELETE FROM orders WHERE id IN (SELECT id FROM lt_orders);
DELETE FROM checkouts WHERE buyer_id IN (SELECT id FROM lt_users);
DELETE FROM behavior_events WHERE user_id IN (SELECT id FROM lt_users);
DELETE FROM recommendation_requests WHERE user_id IN (SELECT id FROM lt_users);
DELETE FROM users WHERE id IN (SELECT id FROM lt_users);   -- cart, phiên, privacy xóa theo CASCADE
COMMIT;
