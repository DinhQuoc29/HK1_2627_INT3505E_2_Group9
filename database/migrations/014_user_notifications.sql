-- Transactional in-app notifications. The event key makes retries idempotent.
BEGIN;

CREATE TABLE user_notifications (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users (id),
    event_key text NOT NULL CHECK (nullif(btrim(event_key), '') IS NOT NULL),
    kind text NOT NULL CHECK (kind IN (
        'order_placed', 'order_confirmed', 'order_dispatched', 'order_delivered',
        'order_cancelled', 'cod_collected', 'case_opened', 'case_decided',
        'return_received', 'refund_recorded'
    )),
    shop_order_id bigint NOT NULL REFERENCES shop_orders (id),
    shop_id bigint NOT NULL REFERENCES shops (id),
    case_id bigint REFERENCES order_cases (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz,
    CONSTRAINT user_notifications_event_key UNIQUE (user_id, event_key)
);
CREATE INDEX user_notifications_inbox_idx ON user_notifications (user_id, id DESC);
CREATE INDEX user_notifications_unread_idx ON user_notifications (user_id, id DESC) WHERE read_at IS NULL;

COMMIT;
