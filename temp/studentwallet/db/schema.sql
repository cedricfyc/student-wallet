-- =============================================================================
-- StudentWallet database schema (PostgreSQL 13+)
--
-- Part 1: the simulated "bank" (students, accounts, transactions, budgets ...)
-- Part 2: the agent's long-term memory (sessions + append-only event log)
--
-- Safe to run more than once: everything uses IF NOT EXISTS.
-- Run it with:  python -m studentwallet --init-db
--
-- Conventions
--   * Money is NUMERIC(14,2), always positive; the `kind` column says whether
--     it is an expense or income. Never use floats for money.
--   * Timestamps are TIMESTAMPTZ (stored in UTC, shown in Europe/Berlin).
--   * Nothing is hard-deleted: rows get `deleted_at` / a status instead.
-- =============================================================================

-- ------------------------------------------------------------------ PART 1 --

CREATE TABLE IF NOT EXISTS students (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT        NOT NULL,
    email      TEXT UNIQUE,
    timezone   TEXT        NOT NULL DEFAULT 'Europe/Berlin',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS accounts (
    id              BIGSERIAL PRIMARY KEY,
    student_id      BIGINT        NOT NULL REFERENCES students(id),
    name            TEXT          NOT NULL DEFAULT 'Main account',
    currency        CHAR(3)       NOT NULL DEFAULT 'EUR',
    opening_balance NUMERIC(14,2) NOT NULL DEFAULT 0,
    overdraft_limit NUMERIC(14,2) NOT NULL DEFAULT 0,   -- used for "available balance"
    created_at      TIMESTAMPTZ   NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS categories (
    id           SERIAL PRIMARY KEY,
    name         TEXT    NOT NULL UNIQUE,
    is_essential BOOLEAN NOT NULL DEFAULT FALSE   -- rent, groceries... (emergency buffer)
);

CREATE TABLE IF NOT EXISTS recurring_expenses (
    id            BIGSERIAL PRIMARY KEY,
    account_id    BIGINT        NOT NULL REFERENCES accounts(id),
    name          TEXT          NOT NULL,
    amount        NUMERIC(14,2) NOT NULL CHECK (amount > 0),
    currency      CHAR(3)       NOT NULL DEFAULT 'EUR',
    category_id   INT           REFERENCES categories(id),
    frequency     TEXT          NOT NULL CHECK (frequency IN ('weekly','monthly','quarterly','yearly')),
    next_due_date DATE          NOT NULL,
    status        TEXT          NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused','cancelled')),
    created_at    TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ   NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS transactions (
    id           BIGSERIAL PRIMARY KEY,
    account_id   BIGINT        NOT NULL REFERENCES accounts(id),
    kind         TEXT          NOT NULL CHECK (kind IN ('expense','income')),
    amount       NUMERIC(14,2) NOT NULL CHECK (amount > 0),
    currency     CHAR(3)       NOT NULL DEFAULT 'EUR',
    category_id  INT           REFERENCES categories(id),
    merchant     TEXT,
    description  TEXT,
    occurred_at  TIMESTAMPTZ   NOT NULL,
    -- 'posted' = money has moved, 'pending' = authorised but not booked,
    -- 'expected' = a future deposit (shown by retrieve_income)
    status       TEXT          NOT NULL DEFAULT 'posted' CHECK (status IN ('posted','pending','expected')),
    reviewed     BOOLEAN       NOT NULL DEFAULT FALSE,   -- mark_transaction_reviewed
    recurring_id BIGINT        REFERENCES recurring_expenses(id),
    source       TEXT          NOT NULL DEFAULT 'manual',  -- 'manual' | 'agent' | 'import'
    deleted_at   TIMESTAMPTZ,                              -- soft delete (remove_expense)
    created_at   TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ   NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_tx_account_date ON transactions (account_id, occurred_at DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_tx_category ON transactions (category_id);

CREATE TABLE IF NOT EXISTS budgets (
    id          BIGSERIAL PRIMARY KEY,
    account_id  BIGINT        NOT NULL REFERENCES accounts(id),
    category_id INT           NOT NULL REFERENCES categories(id),
    period      CHAR(7)       NOT NULL CHECK (period ~ '^\d{4}-(0[1-9]|1[0-2])$'),  -- 'YYYY-MM'
    amount      NUMERIC(14,2) NOT NULL CHECK (amount >= 0),
    currency    CHAR(3)       NOT NULL DEFAULT 'EUR',
    updated_at  TIMESTAMPTZ   NOT NULL DEFAULT now(),
    UNIQUE (account_id, category_id, period)
);

CREATE TABLE IF NOT EXISTS savings_goals (
    id            BIGSERIAL PRIMARY KEY,
    account_id    BIGINT        NOT NULL REFERENCES accounts(id),
    name          TEXT          NOT NULL,
    target_amount NUMERIC(14,2) NOT NULL CHECK (target_amount > 0),
    saved_amount  NUMERIC(14,2) NOT NULL DEFAULT 0,
    currency      CHAR(3)       NOT NULL DEFAULT 'EUR',
    target_date   DATE          NOT NULL,
    status        TEXT          NOT NULL DEFAULT 'active' CHECK (status IN ('active','reached','cancelled')),
    created_at    TIMESTAMPTZ   NOT NULL DEFAULT now()
);

-- Every write tool adds a row here with the old and new values.
CREATE TABLE IF NOT EXISTS audit_log (
    id          BIGSERIAL PRIMARY KEY,
    entity_type TEXT        NOT NULL,          -- 'transaction', 'budget', ...
    entity_id   BIGINT,
    action      TEXT        NOT NULL,          -- 'create', 'update', 'void', 'review' ...
    old_values  JSONB,
    new_values  JSONB,
    actor       TEXT        NOT NULL DEFAULT 'agent',
    session_id  UUID,                          -- agent_sessions.id when done by the agent
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Handy view: balance per account = opening + posted income - posted expenses.
CREATE OR REPLACE VIEW account_balances AS
SELECT a.id AS account_id,
       a.currency,
       a.opening_balance
         + COALESCE(SUM(CASE WHEN t.kind = 'income'  THEN t.amount END), 0)
         - COALESCE(SUM(CASE WHEN t.kind = 'expense' THEN t.amount END), 0) AS current_balance,
       a.overdraft_limit
FROM accounts a
LEFT JOIN transactions t
       ON t.account_id = a.id AND t.status = 'posted' AND t.deleted_at IS NULL
GROUP BY a.id;

-- ------------------------------------------------------------------ PART 2 --
-- Agent long-term memory. Append-only: the application never updates or
-- deletes rows here.

CREATE TABLE IF NOT EXISTS agent_sessions (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id    BIGINT      NOT NULL REFERENCES students(id),
    budget_policy JSONB       NOT NULL,        -- the limits this session ran with
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS agent_events (
    id         BIGSERIAL PRIMARY KEY,
    session_id UUID        NOT NULL REFERENCES agent_sessions(id),
    turn_id    UUID,                           -- groups all events of one user query
    event_type TEXT        NOT NULL CHECK (event_type IN (
                   'user_query',          -- what the student typed
                   'model_output',        -- raw model reply (may contain tool calls)
                   'tool_call',           -- {"name", "arguments"}
                   'tool_result',         -- {"name", "status", "content"}
                   'assistant_response',  -- final answer shown to the student
                   'budget')),            -- credits spent after the turn
    payload    JSONB       NOT NULL,
    cost       INT         NOT NULL DEFAULT 0,  -- credits charged for this event
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_events_session ON agent_events (session_id, id);
CREATE INDEX IF NOT EXISTS idx_events_turn    ON agent_events (turn_id);
