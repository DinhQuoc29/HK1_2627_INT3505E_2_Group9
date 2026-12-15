-- Additive COD foundation. Existing simulated payments and orders remain readable.
BEGIN;

ALTER TABLE shops
    ADD COLUMN cod_shipping_fee_vnd bigint NOT NULL DEFAULT 0
        CONSTRAINT shops_cod_shipping_fee_nonnegative CHECK (cod_shipping_fee_vnd >= 0);

ALTER TABLE checkouts
    ADD COLUMN payment_method text NOT NULL DEFAULT 'simulated'
        CONSTRAINT checkouts_payment_method CHECK (payment_method IN ('simulated', 'cod')),
    ADD COLUMN recipient_name text,
    ADD COLUMN recipient_phone text,
    ADD COLUMN address_line text,
    ADD COLUMN ward text,
    ADD COLUMN district text,
    ADD COLUMN province_code text,
    ADD COLUMN delivery_note text,
    ADD CONSTRAINT checkouts_cod_delivery_snapshot CHECK (
        payment_method <> 'cod' OR (
            nullif(btrim(recipient_name), '') IS NOT NULL AND
            char_length(recipient_name) <= 120 AND
            nullif(btrim(recipient_phone), '') IS NOT NULL AND
            char_length(recipient_phone) <= 30 AND
            nullif(btrim(address_line), '') IS NOT NULL AND
            char_length(address_line) <= 250 AND
            nullif(btrim(ward), '') IS NOT NULL AND
            char_length(ward) <= 120 AND
            nullif(btrim(district), '') IS NOT NULL AND
            char_length(district) <= 120 AND
            nullif(btrim(province_code), '') IS NOT NULL AND
            char_length(province_code) <= 16 AND
            (delivery_note IS NULL OR char_length(delivery_note) <= 500)
        )
    );

ALTER TABLE shop_orders
    ADD COLUMN confirmed_at timestamptz,
    ADD COLUMN carrier_name text,
    ADD COLUMN tracking_number text;

-- `paid` and `completed` are legacy simulated-payment states. New COD orders
-- start at `placed`; the buyer (or an admin resolving a dispute) records `delivered`.
ALTER TABLE shop_orders DROP CONSTRAINT shop_orders_status_check;
ALTER TABLE shop_orders ADD CONSTRAINT shop_orders_status_check
    CHECK (status IN ('paid', 'placed', 'confirmed', 'shipping', 'completed', 'delivered', 'cancelled'));
ALTER TABLE shop_orders DROP CONSTRAINT shop_orders_dispatch_status;
ALTER TABLE shop_orders ADD CONSTRAINT shop_orders_dispatch_status
    CHECK ((dispatched_at IS NOT NULL) = (status IN ('shipping', 'completed', 'delivered')));
ALTER TABLE shop_orders DROP CONSTRAINT shop_orders_delivery_status;
ALTER TABLE shop_orders ADD CONSTRAINT shop_orders_delivery_status
    CHECK ((delivered_at IS NOT NULL) = (status IN ('completed', 'delivered')));
ALTER TABLE shop_orders ADD CONSTRAINT shop_orders_delivery_details
    CHECK (
        (carrier_name IS NULL AND tracking_number IS NULL) OR
        (nullif(btrim(carrier_name), '') IS NOT NULL AND char_length(carrier_name) <= 120 AND
         nullif(btrim(tracking_number), '') IS NOT NULL AND char_length(tracking_number) <= 120)
    );

-- COD is collected independently for each shop order. `amount_due_vnd` is a
-- stored snapshot; the configured shop fee may change after checkout.
CREATE TABLE cod_order_payments (
    shop_order_id bigint PRIMARY KEY REFERENCES shop_orders (id),
    items_subtotal_vnd bigint NOT NULL CHECK (items_subtotal_vnd > 0),
    shipping_fee_vnd bigint NOT NULL CHECK (shipping_fee_vnd >= 0),
    amount_due_vnd bigint GENERATED ALWAYS AS (items_subtotal_vnd + shipping_fee_vnd) STORED,
    collection_status text NOT NULL DEFAULT 'pending_collection'
        CHECK (collection_status IN ('pending_collection', 'collected', 'voided')),
    collected_at timestamptz,
    collection_actor_id bigint REFERENCES users (id),
    collection_reference text,
    CONSTRAINT cod_collection_evidence CHECK (
        (collection_status IN ('pending_collection', 'voided') AND collected_at IS NULL
            AND collection_actor_id IS NULL AND collection_reference IS NULL)
        OR
        (collection_status = 'collected' AND collected_at IS NOT NULL
            AND collection_actor_id IS NOT NULL
            AND nullif(btrim(collection_reference), '') IS NOT NULL
            AND char_length(collection_reference) <= 200)
    )
);
CREATE INDEX cod_order_payments_status_idx ON cod_order_payments (collection_status, shop_order_id);

COMMIT;
