BEGIN;

CREATE TABLE assistant_sessions (
    id uuid PRIMARY KEY,
    buyer_id bigint NOT NULL REFERENCES users (id),
    title text NOT NULL DEFAULT 'New chat' CHECK (length(title) BETWEEN 1 AND 60),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX assistant_sessions_buyer_recent_idx
    ON assistant_sessions (buyer_id, updated_at DESC, id DESC);

CREATE TABLE assistant_exchanges (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES assistant_sessions (id) ON DELETE CASCADE,
    client_message_id uuid NOT NULL,
    content text NOT NULL CHECK (length(content) BETWEEN 1 AND 1000),
    status text NOT NULL,
    attempt_id uuid,
    lease_expires_at timestamptz,
    reply jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT assistant_exchanges_client_message_key UNIQUE (session_id, client_message_id),
    CONSTRAINT assistant_exchanges_state_check CHECK (
        (status = 'pending' AND attempt_id IS NOT NULL AND lease_expires_at IS NOT NULL AND reply IS NULL)
        OR (status = 'completed' AND attempt_id IS NULL AND lease_expires_at IS NULL
            AND reply IS NOT NULL AND jsonb_typeof(reply) = 'object')
        OR (status = 'failed' AND attempt_id IS NULL AND lease_expires_at IS NULL AND reply IS NULL)
    )
);

CREATE INDEX assistant_exchanges_session_recent_idx
    ON assistant_exchanges (session_id, id DESC);

COMMIT;
