BEGIN;

-- Keep historical checkouts readable while enforcing the new methods on writes.
ALTER TABLE checkouts ALTER COLUMN payment_method DROP DEFAULT;
ALTER TABLE checkouts ADD CONSTRAINT checkouts_new_payment_method
    CHECK (payment_method IN ('cod', 'vnpay')) NOT VALID;

COMMIT;
