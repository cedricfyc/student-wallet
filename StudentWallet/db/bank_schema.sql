-- =============================================================================
-- StudentWallet Simulated Bank & Finance Schema (PostgreSQL)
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
    id            BIGSERIAL      PRIMARY KEY,
    account_id    BIGINT         NOT NULL REFERENCES bank_accounts (id) ON DELETE CASCADE,
    tx_type       TEXT           NOT NULL CHECK (tx_type IN ('income', 'expense')),
    amount        NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    currency      CHAR(3)        NOT NULL DEFAULT 'EUR',
    category      TEXT           NOT NULL,
    merchant      TEXT           NOT NULL DEFAULT '',
    description   TEXT           NOT NULL DEFAULT '',
    occurred_on   DATE           NOT NULL DEFAULT CURRENT_DATE,
    record_source TEXT           NOT NULL DEFAULT 'bank'
                                 CHECK (record_source IN ('bank', 'manual')),
    reviewed      BOOLEAN        NOT NULL DEFAULT FALSE,
    reviewed_at   TIMESTAMPTZ,
    deleted_at    TIMESTAMPTZ,
    void_reason   TEXT           NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ    NOT NULL DEFAULT now()
);


CREATE INDEX IF NOT EXISTS idx_bank_transactions_account_type_date
    ON bank_transactions (account_id, tx_type, occurred_on DESC)
    WHERE deleted_at IS NULL;

-- One-time correction: earlier versions saved manual expenses without lowering
-- bank_accounts.balance. Each existing account is corrected once, then flagged;
-- new accounts start flagged because expenses now update the balance directly.
ALTER TABLE bank_accounts
    ADD COLUMN IF NOT EXISTS expenses_applied BOOLEAN NOT NULL DEFAULT FALSE;

UPDATE bank_accounts a
SET balance = a.balance - COALESCE((
        SELECT SUM(t.amount) FROM bank_transactions t
        WHERE t.account_id = a.id AND t.tx_type = 'expense'
          AND t.record_source = 'manual' AND t.deleted_at IS NULL
    ), 0),
    expenses_applied = TRUE
WHERE NOT a.expenses_applied;

ALTER TABLE bank_accounts ALTER COLUMN expenses_applied SET DEFAULT TRUE;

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
    created_at  TIMESTAMPTZ    NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ    NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_bank_recurring_account_active
    ON bank_recurring_expenses (account_id, active);


CREATE TABLE IF NOT EXISTS bank_expected_income (
    id           BIGSERIAL      PRIMARY KEY,
    account_id   BIGINT         NOT NULL REFERENCES bank_accounts (id) ON DELETE CASCADE,
    name         TEXT           NOT NULL,
    amount       NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    currency     CHAR(3)        NOT NULL DEFAULT 'EUR',
    category     TEXT           NOT NULL DEFAULT 'income',
    expected_day SMALLINT       NOT NULL CHECK (expected_day BETWEEN 1 AND 31),
    frequency    TEXT           NOT NULL DEFAULT 'monthly'
                                CHECK (frequency IN ('weekly', 'monthly', 'yearly', 'once')),
    expected_on  DATE,
    active       BOOLEAN        NOT NULL DEFAULT TRUE,
    created_at   TIMESTAMPTZ    NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_bank_expected_income_account_active
    ON bank_expected_income (account_id, active);


CREATE TABLE IF NOT EXISTS bank_budgets (
    id         BIGSERIAL      PRIMARY KEY,
    account_id BIGINT         NOT NULL REFERENCES bank_accounts (id) ON DELETE CASCADE,
    category   TEXT           NOT NULL,
    period     CHAR(7)        NOT NULL,  -- YYYY-MM
    amount     NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    currency   CHAR(3)        NOT NULL DEFAULT 'EUR',
    created_at TIMESTAMPTZ    NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ    NOT NULL DEFAULT now(),
    UNIQUE (account_id, category, period)
);

CREATE INDEX IF NOT EXISTS idx_bank_budgets_account_period
    ON bank_budgets (account_id, period);


CREATE TABLE IF NOT EXISTS bank_savings_goals (
    id             BIGSERIAL      PRIMARY KEY,
    account_id     BIGINT         NOT NULL REFERENCES bank_accounts (id) ON DELETE CASCADE,
    name           TEXT           NOT NULL,
    target_amount  NUMERIC(12, 2) NOT NULL CHECK (target_amount > 0),
    current_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (current_amount >= 0),
    currency       CHAR(3)        NOT NULL DEFAULT 'EUR',
    target_date    DATE           NOT NULL,
    status         TEXT           NOT NULL DEFAULT 'active'
                                  CHECK (status IN ('active', 'completed', 'cancelled')),
    created_at     TIMESTAMPTZ    NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_bank_savings_goals_account_status
    ON bank_savings_goals (account_id, status);


CREATE TABLE IF NOT EXISTS bank_recurring_income (
    id          BIGSERIAL      PRIMARY KEY,
    account_id  BIGINT         NOT NULL REFERENCES bank_accounts (id) ON DELETE CASCADE,
    name        TEXT           NOT NULL,
    amount      NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    category    TEXT           NOT NULL,
    pay_day     SMALLINT       NOT NULL CHECK (pay_day BETWEEN 1 AND 31),
    frequency   TEXT           NOT NULL DEFAULT 'monthly'
                               CHECK (frequency IN ('weekly', 'monthly', 'yearly')),
    active      BOOLEAN        NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ    NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ    NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_bank_recurring_income_account_active
    ON bank_recurring_income (account_id, active);


CREATE TABLE IF NOT EXISTS bank_audit_events (
    id          BIGSERIAL   PRIMARY KEY,
    account_id  BIGINT      NOT NULL REFERENCES bank_accounts (id) ON DELETE CASCADE,
    entity_type TEXT        NOT NULL,
    entity_id   BIGINT      NOT NULL,
    action      TEXT        NOT NULL,
    old_values  JSONB,
    new_values  JSONB,
    note        TEXT        NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_bank_audit_events_account_entity
    ON bank_audit_events (account_id, entity_type, entity_id, created_at DESC);

