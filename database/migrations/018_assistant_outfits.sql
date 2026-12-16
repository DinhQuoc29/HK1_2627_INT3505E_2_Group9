BEGIN;

CREATE TABLE assistant_outfit_previews (
    exchange_id bigint NOT NULL REFERENCES assistant_exchanges (id) ON DELETE CASCADE,
    option text NOT NULL CHECK (option IN ('A', 'B')),
    image bytea NOT NULL CHECK (octet_length(image) BETWEEN 1 AND 2097152),
    PRIMARY KEY (exchange_id, option)
);

COMMIT;
