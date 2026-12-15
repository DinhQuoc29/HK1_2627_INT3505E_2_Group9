BEGIN;

CREATE TABLE seller_applications (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users (id),
    shop_name text NOT NULL CHECK (length(btrim(shop_name)) BETWEEN 1 AND 100),
    shop_slug text NOT NULL CHECK (shop_slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
    province_code text NOT NULL,
    contact_phone text NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at timestamptz NOT NULL DEFAULT now(),
    reviewed_at timestamptz,
    reviewed_by bigint REFERENCES users (id),
    rejection_reason text,
    shop_id bigint UNIQUE REFERENCES shops (id),
    CONSTRAINT seller_applications_review_state CHECK (
        (status = 'pending' AND reviewed_at IS NULL AND reviewed_by IS NULL
            AND rejection_reason IS NULL AND shop_id IS NULL)
        OR (status = 'approved' AND reviewed_at IS NOT NULL AND reviewed_by IS NOT NULL
            AND rejection_reason IS NULL AND shop_id IS NOT NULL)
        OR (status = 'rejected' AND reviewed_at IS NOT NULL AND reviewed_by IS NOT NULL
            AND rejection_reason IS NOT NULL AND shop_id IS NULL)
    )
);

CREATE UNIQUE INDEX seller_applications_one_pending_per_user
    ON seller_applications (user_id) WHERE status = 'pending';
CREATE INDEX seller_applications_user_recent_idx ON seller_applications (user_id, id DESC);
CREATE INDEX seller_applications_status_recent_idx ON seller_applications (status, id DESC);

-- One account may now receive both buyer and seller notifications.
ALTER TABLE user_notifications ADD COLUMN audience text NOT NULL DEFAULT 'buyer'
    CHECK (audience IN ('buyer', 'seller', 'admin'));
UPDATE user_notifications n SET audience = u.role
    FROM users u WHERE u.id = n.user_id AND u.role IN ('seller', 'admin');

COMMIT;
