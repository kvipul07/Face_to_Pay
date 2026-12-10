-- ============================================================
-- Face-to-Pay  ·  PostgreSQL Migration  ·  V003
-- Sequential numeric Transaction Reference (txn_number)
-- ============================================================

BEGIN;

CREATE SEQUENCE IF NOT EXISTS txn_display_seq START WITH 10000001;

ALTER TABLE transactions
    ADD COLUMN IF NOT EXISTS txn_number BIGINT;

-- Backfill existing rows chronologically so every row gets a normal numeric reference
WITH ordered AS (
    SELECT txn_id, nextval('txn_display_seq') AS seq_val
    FROM (
        SELECT txn_id
        FROM transactions
        WHERE txn_number IS NULL
        ORDER BY created_at ASC, txn_id ASC
    ) sub
)
UPDATE transactions t
SET txn_number = ordered.seq_val
FROM ordered
WHERE t.txn_id = ordered.txn_id;

CREATE UNIQUE INDEX IF NOT EXISTS idx_txn_number_unique
    ON transactions (txn_number)
    WHERE txn_number IS NOT NULL;

COMMIT;
