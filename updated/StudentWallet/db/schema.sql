-- Idempotent PostgreSQL schema for StudentWallet agent sessions, audit events, and facts.
-- LangGraph's PostgresSaver.setup() creates its own checkpoint tables separately.

CREATE TABLE IF NOT EXISTS agent_sessions (
    id            BIGSERIAL PRIMARY KEY,
    student_id    TEXT        NOT NULL,
    budget_policy JSONB       NOT NULL,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at      TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_agent_sessions_student_id
    ON agent_sessions (student_id, started_at DESC);

CREATE TABLE IF NOT EXISTS agent_events (
    id         BIGSERIAL PRIMARY KEY,
    session_id BIGINT      NOT NULL REFERENCES agent_sessions (id) ON DELETE CASCADE,
    turn_id    TEXT        NOT NULL,
    event_type TEXT        NOT NULL,
    payload    JSONB       NOT NULL,
    cost       INTEGER     NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_agent_events_session_turn
    ON agent_events (session_id, turn_id, id);

CREATE INDEX IF NOT EXISTS idx_agent_events_type
    ON agent_events (event_type);

CREATE TABLE IF NOT EXISTS agent_facts (
    id         BIGSERIAL PRIMARY KEY,
    student_id TEXT        NOT NULL,
    fact       TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_agent_facts_student_id
    ON agent_facts (student_id, id DESC);