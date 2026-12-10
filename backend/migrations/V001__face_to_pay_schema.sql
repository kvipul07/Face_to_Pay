-- ============================================================
-- Face-to-Pay  ·  PostgreSQL Migration  ·  V001
-- Production-grade schema with GDPR-aware cascading
-- ============================================================
-- Prerequisites:
--   CREATE EXTENSION IF NOT EXISTS "pgcrypto";   -- gen_random_uuid()
--   CREATE EXTENSION IF NOT EXISTS "pgvector";    -- OPTIONAL, for vector search
-- ============================================================

BEGIN;

-- ────────────────────────────────────────────────────────────
-- 0. Extensions
-- ────────────────────────────────────────────────────────────
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ────────────────────────────────────────────────────────────
-- 1. ENUM types
-- ────────────────────────────────────────────────────────────
DO $$ BEGIN
    CREATE TYPE user_status      AS ENUM ('active', 'suspended', 'deleted');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE wallet_status    AS ENUM ('active', 'frozen', 'closed');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE txn_status       AS ENUM ('pending', 'completed', 'failed', 'flagged');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ────────────────────────────────────────────────────────────
-- 2. USERS
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
    user_id       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name  VARCHAR(120)  NOT NULL,
    status        user_status   NOT NULL DEFAULT 'active',
    created_at    TIMESTAMPTZ   NOT NULL DEFAULT now()
);

COMMENT ON TABLE  users IS 'Registered Face-to-Pay participants.';
COMMENT ON COLUMN users.status IS 'Lifecycle state: active → suspended → deleted (GDPR erasure).';

-- ────────────────────────────────────────────────────────────
-- 3. CONSENT RECORDS
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS consent_records (
    consent_id       UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID         NOT NULL
                        REFERENCES users(user_id)
                        ON DELETE CASCADE,           -- purge on user deletion
    consent_version  VARCHAR(32)  NOT NULL,           -- e.g. "v2.1"
    granted_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    revoked_at       TIMESTAMPTZ                      -- NULL = still active
);

CREATE INDEX IF NOT EXISTS idx_consent_user
    ON consent_records (user_id);

CREATE INDEX IF NOT EXISTS idx_consent_active
    ON consent_records (user_id)
    WHERE revoked_at IS NULL;

COMMENT ON TABLE  consent_records IS 'Audit-grade biometric-consent log; immutable rows, soft-revoked via revoked_at.';

-- ────────────────────────────────────────────────────────────
-- 4. BIOMETRIC TEMPLATES
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS biometric_templates (
    template_id    UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id        UUID         NOT NULL UNIQUE
                        REFERENCES users(user_id)
                        ON DELETE CASCADE,           -- GDPR: purge biometric data
    embedding      BYTEA        NOT NULL,             -- AES-encrypted face embedding
    model_version  VARCHAR(64)  NOT NULL,             -- e.g. "arcface-r100-v2"
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
);

COMMENT ON TABLE  biometric_templates IS 'One encrypted face embedding per user.  Deleted on consent revocation / user erasure.';
COMMENT ON COLUMN biometric_templates.embedding IS 'Encrypted 512-d float vector stored as bytea; decrypted only inside the matching enclave.';

-- ────────────────────────────────────────────────────────────
-- 5. WALLETS
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS wallets (
    wallet_id     UUID           PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       UUID           NOT NULL UNIQUE
                        REFERENCES users(user_id)
                        ON DELETE CASCADE,
    demo_balance  NUMERIC(12,2)  NOT NULL DEFAULT 0.00
                        CHECK (demo_balance >= 0),
    status        wallet_status  NOT NULL DEFAULT 'active',
    updated_at    TIMESTAMPTZ    NOT NULL DEFAULT now()
);

COMMENT ON TABLE wallets IS 'Demo wallet; one per user.  Balance is unsigned.';

-- ────────────────────────────────────────────────────────────
-- 6. TRANSACTIONS
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS transactions (
    txn_id           UUID           PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id        UUID
                        REFERENCES users(user_id)
                        ON DELETE SET NULL,          -- preserve ledger after erasure
    receiver_id      UUID
                        REFERENCES users(user_id)
                        ON DELETE SET NULL,
    amount           NUMERIC(12,2)  NOT NULL
                        CHECK (amount > 0),
    idempotency_key  VARCHAR(128)   NOT NULL UNIQUE,
    status           txn_status     NOT NULL DEFAULT 'pending',
    created_at       TIMESTAMPTZ    NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_txn_sender
    ON transactions (sender_id);

CREATE INDEX IF NOT EXISTS idx_txn_receiver
    ON transactions (receiver_id);

CREATE INDEX IF NOT EXISTS idx_txn_created
    ON transactions (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_txn_idempotency
    ON transactions (idempotency_key);          -- already UNIQUE, but explicit for clarity

COMMENT ON TABLE  transactions IS 'Immutable payment ledger.  sender/receiver NULLed on GDPR erasure; row kept for audit.';
COMMENT ON COLUMN transactions.idempotency_key IS 'Client-supplied key to prevent duplicate charges on retries.';

-- ────────────────────────────────────────────────────────────
-- 7. AUDIT EVENTS
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS audit_events (
    event_id    UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id    UUID                       -- nullable; SET NULL on user deletion
                        REFERENCES users(user_id)
                        ON DELETE SET NULL,
    event_type  VARCHAR(64)  NOT NULL,      -- e.g. "face.match", "payment.authorize"
    outcome     VARCHAR(32)  NOT NULL,      -- e.g. "success", "denied", "error"
    details     JSONB        NOT NULL DEFAULT '{}',
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_audit_actor
    ON audit_events (actor_id);

CREATE INDEX IF NOT EXISTS idx_audit_type
    ON audit_events (event_type);

CREATE INDEX IF NOT EXISTS idx_audit_created
    ON audit_events (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_audit_details
    ON audit_events USING GIN (details);     -- JSONB queries

COMMENT ON TABLE audit_events IS 'Append-only security/compliance event log.';

-- ────────────────────────────────────────────────────────────
-- 8. RISK FLAGS
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS risk_flags (
    flag_id        UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
    txn_id         UUID          NOT NULL
                        REFERENCES transactions(txn_id)
                        ON DELETE CASCADE,
    reason_code    VARCHAR(64)   NOT NULL,   -- e.g. "velocity_breach", "low_confidence"
    score          FLOAT         NOT NULL
                        CHECK (score >= 0 AND score <= 1),
    review_status  VARCHAR(32)   NOT NULL DEFAULT 'pending',
    created_at     TIMESTAMPTZ   NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_risk_txn
    ON risk_flags (txn_id);

CREATE INDEX IF NOT EXISTS idx_risk_status
    ON risk_flags (review_status)
    WHERE review_status = 'pending';

COMMENT ON TABLE risk_flags IS 'Per-transaction fraud/risk indicators for manual or automated review.';

-- ────────────────────────────────────────────────────────────
-- 9. Security state tables (PIN hashes, lockouts, scan nonces)
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_pins (
    user_id   VARCHAR(64) PRIMARY KEY,
    pin_hash  BYTEA       NOT NULL
);

CREATE TABLE IF NOT EXISTS pin_lockouts (
    user_id       VARCHAR(64)      PRIMARY KEY,
    fail_count    INTEGER          NOT NULL DEFAULT 0,
    locked_until  DOUBLE PRECISION NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS used_scan_nonces (
    jti         VARCHAR(64)      PRIMARY KEY,
    expires_at  DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_used_scan_nonces_exp
    ON used_scan_nonces (expires_at);

-- ────────────────────────────────────────────────────────────
-- 10. Helper: trigger to auto-update wallets.updated_at
-- ────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION trg_set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS wallets_updated_at ON wallets;
CREATE TRIGGER wallets_updated_at
    BEFORE UPDATE ON wallets
    FOR EACH ROW
    EXECUTE FUNCTION trg_set_updated_at();

COMMIT;


-- ============================================================
-- ROLLBACK MIGRATION  (run inside a separate transaction)
-- ============================================================
-- BEGIN;
--
-- DROP TRIGGER  IF EXISTS wallets_updated_at ON wallets;
-- DROP FUNCTION IF EXISTS trg_set_updated_at();
--
-- DROP TABLE IF EXISTS risk_flags        CASCADE;
-- DROP TABLE IF EXISTS audit_events      CASCADE;
-- DROP TABLE IF EXISTS transactions      CASCADE;
-- DROP TABLE IF EXISTS wallets           CASCADE;
-- DROP TABLE IF EXISTS biometric_templates CASCADE;
-- DROP TABLE IF EXISTS consent_records   CASCADE;
-- DROP TABLE IF EXISTS users             CASCADE;
--
-- DROP TYPE IF EXISTS txn_status;
-- DROP TYPE IF EXISTS wallet_status;
-- DROP TYPE IF EXISTS user_status;
--
-- COMMIT;
