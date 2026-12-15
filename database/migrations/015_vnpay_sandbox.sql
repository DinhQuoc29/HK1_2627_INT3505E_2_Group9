-- Reserve inventory for a VNPay sandbox checkout until the signed IPN settles it.
BEGIN;

ALTER TABLE checkouts DROP CONSTRAINT checkouts_payment_method;
ALTER TABLE checkouts ADD CONSTRAINT checkouts_payment_method
    CHECK (payment_method IN ('simulated', 'cod', 'vnpay'));
ALTER TABLE checkouts DROP CONSTRAINT checkouts_cod_delivery_snapshot;
ALTER TABLE checkouts ADD CONSTRAINT checkouts_prepaid_delivery_snapshot CHECK (
    payment_method NOT IN ('cod', 'vnpay') OR (
        nullif(btrim(recipient_name), '') IS NOT NULL AND char_length(recipient_name) <= 120 AND
        nullif(btrim(recipient_phone), '') IS NOT NULL AND char_length(recipient_phone) <= 30 AND
        nullif(btrim(address_line), '') IS NOT NULL AND char_length(address_line) <= 250 AND
        nullif(btrim(ward), '') IS NOT NULL AND char_length(ward) <= 120 AND
        nullif(btrim(district), '') IS NOT NULL AND char_length(district) <= 120 AND
        nullif(btrim(province_code), '') IS NOT NULL AND char_length(province_code) <= 16 AND
        (delivery_note IS NULL OR char_length(delivery_note) <= 500)
    )
);

ALTER TABLE shop_orders DROP CONSTRAINT shop_orders_status_check;
ALTER TABLE shop_orders ADD CONSTRAINT shop_orders_status_check CHECK (
    status IN ('awaiting_payment', 'paid', 'placed', 'confirmed', 'shipping', 'completed', 'delivered', 'cancelled')
);
ALTER TABLE shop_orders DROP CONSTRAINT shop_orders_dispatch_status;
ALTER TABLE shop_orders ADD CONSTRAINT shop_orders_dispatch_status CHECK (
    (status IN ('shipping', 'completed', 'delivered') AND dispatched_at IS NOT NULL)
    OR (status IN ('awaiting_payment', 'paid', 'placed', 'confirmed') AND dispatched_at IS NULL)
    OR status = 'cancelled'
);

CREATE TABLE vnpay_payment_intents (
    checkout_id bigint PRIMARY KEY REFERENCES checkouts (id),
    txn_ref text NOT NULL UNIQUE CHECK (txn_ref ~ '^[A-Za-z0-9]{1,100}$'),
    amount_vnd bigint NOT NULL CHECK (amount_vnd BETWEEN 1 AND 9999999999),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending', 'paid', 'failed', 'expired', 'late_paid'
    )),
    payment_url text NOT NULL,
    vnp_create_date text NOT NULL CHECK (vnp_create_date ~ '^[0-9]{14}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    finalized_at timestamptz,
    response_code text,
    transaction_no text,
    pay_date text,
    CONSTRAINT vnpay_intent_times CHECK (expires_at > created_at),
    CONSTRAINT vnpay_intent_finalized CHECK ((status = 'pending') = (finalized_at IS NULL))
);
CREATE INDEX vnpay_payment_intents_expiry_idx ON vnpay_payment_intents (expires_at)
    WHERE status = 'pending';

CREATE TABLE vnpay_order_amounts (
    shop_order_id bigint PRIMARY KEY REFERENCES shop_orders (id),
    items_subtotal_vnd bigint NOT NULL CHECK (items_subtotal_vnd > 0),
    shipping_fee_vnd bigint NOT NULL CHECK (shipping_fee_vnd >= 0),
    amount_vnd bigint GENERATED ALWAYS AS (items_subtotal_vnd + shipping_fee_vnd) STORED
);

CREATE TABLE vnpay_refunds (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    checkout_id bigint NOT NULL REFERENCES vnpay_payment_intents (checkout_id),
    shop_order_id bigint REFERENCES shop_orders (id),
    request_id text NOT NULL UNIQUE CHECK (request_id ~ '^[A-Za-z0-9]{1,32}$'),
    amount_vnd bigint NOT NULL CHECK (amount_vnd > 0),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending', 'sending', 'confirmed', 'failed', 'needs_review'
    )),
    requested_by bigint REFERENCES users (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    finalized_at timestamptz,
    response_code text,
    response_id text,
    transaction_no text,
    CONSTRAINT vnpay_refund_finalized CHECK ((status IN ('pending', 'sending')) = (finalized_at IS NULL))
);
CREATE UNIQUE INDEX vnpay_refunds_order_idx ON vnpay_refunds (shop_order_id)
    WHERE shop_order_id IS NOT NULL;
CREATE UNIQUE INDEX vnpay_refunds_late_idx ON vnpay_refunds (checkout_id)
    WHERE shop_order_id IS NULL;

COMMIT;
