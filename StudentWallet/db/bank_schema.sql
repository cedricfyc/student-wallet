-- =============================================================================
-- StudentWallet Simulated Bank Schema (PostgreSQL)
-- =============================================================================
-- Holds student checking accounts, income/expense transactions, and recurring
-- expenses. Designed to live in the same PostgreSQL database as db/schema.sql.
-- =============================================================================

CREATE TABLE IF NOT EXISTS bank_accounts (
    id           BIGSERIAL      PRIMARY KEY,
    student_id   TEXT           NOT NULL,
    account_name TEXT           NOT NULL DEFAULT 'Student Checking',
    currency     CHAR(3)        NOT NULL DEFAULT 'EUR',
    balance      NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    created_at   TIMESTAMPTZ    NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_bank_accounts_student_id
    ON bank_accounts (student_id);


CREATE TABLE IF NOT EXISTS bank_transactions (
    id          BIGSERIAL      PRIMARY KEY,
    account_id  BIGINT         NOT NULL REFERENCES bank_accounts (id) ON DELETE CASCADE,
    tx_type     TEXT           NOT NULL CHECK (tx_type IN ('income', 'expense')),
    amount      NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    category    TEXT           NOT NULL,
    description TEXT           NOT NULL DEFAULT '',
    occurred_on DATE           NOT NULL DEFAULT CURRENT_DATE,
    created_at  TIMESTAMPTZ    NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_bank_transactions_account_type_date
    ON bank_transactions (account_id, tx_type, occurred_on DESC);


CREATE TABLE IF NOT EXISTS bank_recurring_expenses (
    id          BIGSERIAL      PRIMARY KEY,
    account_id  BIGINT         NOT NULL REFERENCES bank_accounts (id) ON DELETE CASCADE,
    name        TEXT           NOT NULL,
    amount      NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    category    TEXT           NOT NULL,
    billing_day SMALLINT       NOT NULL CHECK (billing_day BETWEEN 1 AND 31),
    frequency   TEXT           NOT NULL DEFAULT 'monthly'
                               CHECK (frequency IN ('weekly', 'monthly', 'yearly')),
    active      BOOLEAN        NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ    NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_bank_recurring_account_active
    ON bank_recurring_expenses (account_id, active);