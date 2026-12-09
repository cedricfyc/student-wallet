-- Long-term memory schema (safe to re-run).
-- The conversation itself (messages + budget ledger) is stored by LangGraph's
-- PostgresSaver in its own tables; these three tables are ours.

CREATE TABLE IF NOT EXISTS agent_sessions (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id     TEXT        NOT NULL,
    budget_policy  JSONB       NOT NULL,
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at       TIMESTAMPTZ
);

-- Append-only audit log. `cost` is the credits charged by that event
-- (model_output and tool_call events), so spending can be summed with SQL.
CREATE TABLE IF NOT EXISTS agent_events (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id  UUID        NOT NULL REFERENCES agent_sessions(id),
    turn_id     UUID,
    event_type  TEXT        NOT NULL,   -- user_query | model_output | tool_call | tool_result
                                        -- | assistant_response | budget | error
    payload     JSONB       NOT NULL,
    cost        INTEGER     NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_events_turn_idx    ON agent_events (turn_id, id);
CREATE INDEX IF NOT EXISTS agent_events_session_idx ON agent_events (session_id, id);

-- Facts about the student that are added to the system prompt.
CREATE TABLE IF NOT EXISTS agent_facts (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    student_id  TEXT        NOT NULL,
    fact        TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_facts_student_idx ON agent_facts (student_id, id DESC);
