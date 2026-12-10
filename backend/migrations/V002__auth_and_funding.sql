-- ============================================================
-- Face-to-Pay  ·  PostgreSQL Migration  ·  V002
-- Individual Authentication, Sessions, Funding Methods & Top-ups
-- ============================================================

BEGIN;

-- 1. Extend users table for individual credentials
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS email         VARCHAR(255),
    ADD COLUMN IF NOT EXISTS phone_number  VARCHAR(32),
    ADD COLUMN IF NOT EXISTS password_hash BYTEA,
    ADD COLUMN IF NOT EXISTS pin_hash      BYTEA;

CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_unique
    ON users (LOWER(email))
    WHERE email IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_users_phone_unique
    ON users (phone_number)
    WHERE phone_number IS NOT NULL;

-- 2. Extend transactions for wallet top-ups & descriptions
ALTER TABLE transactions
    ADD COLUMN IF NOT EXISTS txn_type    VARCHAR(32)  NOT NULL DEFAULT 'p2p_transfer',
    ADD COLUMN IF NOT EXISTS description VARCHAR(255);

-- 3. Auth Sessions (supports JWT revocation on /auth/logout)
CREATE TABLE IF NOT EXISTS auth_sessions (
    jti         VARCHAR(64)  PRIMARY KEY,
    user_id     UUID         NOT NULL
                    REFERENCES users(user_id)
                    ON DELETE CASCADE,
    revoked_at  TIMESTAMPTZ,
    expires_at  TIMESTAMPTZ  NOT NULL,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_user
    ON auth_sessions (user_id);

-- 4. Funding Methods (UPI, Debit/Credit Card, Net Banking)
CREATE TABLE IF NOT EXISTS funding_methods (
    method_id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            UUID         NOT NULL
                           REFERENCES users(user_id)
                           ON DELETE CASCADE,
    method_type        VARCHAR(32)  NOT NULL, -- 'upi' | 'card' | 'netbanking'
    label              VARCHAR(120) NOT NULL,
    masked_identifier  VARCHAR(128) NOT NULL,
    details_json       JSONB        NOT NULL DEFAULT '{}',
    is_default         BOOLEAN      NOT NULL DEFAULT false,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_funding_methods_user
    ON funding_methods (user_id);

COMMIT;
