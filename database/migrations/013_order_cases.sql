-- Manual COD delivery disputes and returns. Existing shop orders remain readable.
BEGIN;

-- Admin may cancel a dispatched order after a delivery dispute. Stock is restored
-- separately, only after the parcel is physically returned to the shop.
ALTER TABLE shop_orders DROP CONSTRAINT shop_orders_dispatch_status;
ALTER TABLE shop_orders ADD CONSTRAINT shop_orders_dispatch_status CHECK (
    (status IN ('shipping', 'completed', 'delivered') AND dispatched_at IS NOT NULL)
    OR (status IN ('paid', 'placed', 'confirmed') AND dispatched_at IS NULL)
    OR status = 'cancelled'
);

CREATE TABLE order_cases (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_order_id bigint NOT NULL REFERENCES shop_orders (id),
    buyer_id bigint NOT NULL REFERENCES users (id),
    kind text NOT NULL CHECK (kind IN ('delivery_issue', 'return_request')),
    reason text NOT NULL,
    details text NOT NULL DEFAULT '' CHECK (char_length(details) <= 1000),
    status text NOT NULL DEFAULT 'open' CHECK (status IN (
        'open', 'approved', 'rejected', 'resolved_delivered', 'resolved_cancelled',
        'returned', 'refund_pending', 'refunded'
    )),
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz,
    decision text CHECK (decision IS NULL OR decision IN ('approve', 'reject', 'confirm_delivered', 'cancel_delivery')),
    decision_actor_id bigint REFERENCES users (id),
    decision_reason text CHECK (decision_reason IS NULL OR char_length(decision_reason) <= 1000),
    returned_at timestamptz,
    stock_restored_at timestamptz,
    refund_amount_vnd bigint CHECK (refund_amount_vnd IS NULL OR refund_amount_vnd > 0),
    refunded_at timestamptz,
    refund_actor_id bigint REFERENCES users (id),
    refund_reference text CHECK (refund_reference IS NULL OR (
        nullif(btrim(refund_reference), '') IS NOT NULL AND char_length(refund_reference) <= 200
    )),
    CONSTRAINT order_cases_one_per_kind UNIQUE (shop_order_id, kind),
    CONSTRAINT order_cases_reason CHECK (
        (kind = 'delivery_issue' AND reason = 'not_received') OR
        (kind = 'return_request' AND reason IN ('damaged', 'wrong_item', 'not_as_described'))
    ),
    CONSTRAINT order_cases_decision CHECK (
        (status = 'open' AND decided_at IS NULL AND decision IS NULL AND decision_actor_id IS NULL
            AND decision_reason IS NULL)
        OR (status <> 'open' AND decided_at IS NOT NULL AND decision IS NOT NULL AND decision_actor_id IS NOT NULL
            AND nullif(btrim(decision_reason), '') IS NOT NULL)
    ),
    CONSTRAINT order_cases_refund_evidence CHECK (
        (status IN ('refund_pending', 'refunded')) = (refund_amount_vnd IS NOT NULL)
        AND (status = 'refunded') = (refunded_at IS NOT NULL AND refund_actor_id IS NOT NULL
            AND refund_reference IS NOT NULL)
    ),
    CONSTRAINT order_cases_return_stock CHECK (
        (returned_at IS NULL) = (stock_restored_at IS NULL)
    )
);
CREATE INDEX order_cases_buyer_idx ON order_cases (buyer_id, id DESC);
CREATE INDEX order_cases_status_idx ON order_cases (status, id DESC);
CREATE INDEX order_cases_order_idx ON order_cases (shop_order_id, id DESC);

COMMIT;
