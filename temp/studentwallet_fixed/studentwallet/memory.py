"""Long-term memory, implemented by hand on top of PostgreSQL.

LangGraph's checkpointer keeps the CONVERSATION (messages, budget ledger).
This module keeps what must outlive a conversation or be queryable with SQL:

    1. an append-only EVENT LOG: every user query, model call, tool call,
       tool result, final answer and budget summary (table agent_events);
    2. FACTS about the student that are injected into the system prompt
       (table agent_facts), e.g. "monthly budget is 400 EUR".

Two implementations of the same small interface: Postgres (production) and
in-memory (tests / --no-db).
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any, Optional

# Event types stored in agent_events.event_type
USER_QUERY = "user_query"
MODEL_OUTPUT = "model_output"
TOOL_CALL = "tool_call"
TOOL_RESULT = "tool_result"
ASSISTANT_RESPONSE = "assistant_response"
BUDGET = "budget"
ERROR = "error"


class LongTermMemory(ABC):
    @abstractmethod
    def start_session(self, student_id: str, policy: dict[str, Any]) -> str:
        """Create a session row and return its id."""

    @abstractmethod
    def end_session(self, session_id: str) -> None: ...

    @abstractmethod
    def log_event(self, session_id: str, turn_id: Optional[str], event_type: str,
                  payload: dict[str, Any], cost: int = 0) -> None:
        """Append one event to the audit log."""

    @abstractmethod
    def remember(self, student_id: str, fact: str) -> None:
        """Store a fact about the student."""

    @abstractmethod
    def facts(self, student_id: str, limit: int = 10) -> list[str]:
        """Most recent facts, newest first."""


class InMemoryLongTermMemory(LongTermMemory):
    """Plain Python lists. Not persistent."""

    def __init__(self) -> None:
        self.sessions: list[dict] = []
        self.events: list[dict] = []
        self._facts: list[tuple[str, str]] = []

    def start_session(self, student_id, policy):
        self.sessions.append({"student_id": student_id, "policy": policy})
        return str(len(self.sessions))

    def end_session(self, session_id):
        pass

    def log_event(self, session_id, turn_id, event_type, payload, cost=0):
        self.events.append({"session_id": session_id, "turn_id": turn_id,
                            "event_type": event_type, "payload": payload, "cost": cost})

    def remember(self, student_id, fact):
        self._facts.append((student_id, fact))

    def facts(self, student_id, limit=10):
        mine = [f for s, f in self._facts if s == student_id]
        return mine[::-1][:limit]


class PostgresLongTermMemory(LongTermMemory):
    """Uses studentwallet.database.Database (one short transaction per call)."""

    def __init__(self, db) -> None:
        self._db = db

    @staticmethod
    def _json(obj):
        from psycopg.types.json import Jsonb
        return Jsonb(obj, dumps=lambda o: json.dumps(o, default=str, ensure_ascii=False))

    def start_session(self, student_id, policy):
        row = self._db.fetch_one(
            "INSERT INTO agent_sessions (student_id, budget_policy) VALUES (%s, %s) RETURNING id",
            (student_id, self._json(policy)),
        )
        return str(row["id"])

    def end_session(self, session_id):
        self._db.execute("UPDATE agent_sessions SET ended_at = now() WHERE id = %s", (session_id,))

    def log_event(self, session_id, turn_id, event_type, payload, cost=0):
        self._db.execute(
            "INSERT INTO agent_events (session_id, turn_id, event_type, payload, cost) "
            "VALUES (%s, %s, %s, %s, %s)",
            (session_id, turn_id, event_type, self._json(payload), cost),
        )

    def remember(self, student_id, fact):
        self._db.execute(
            "INSERT INTO agent_facts (student_id, fact) VALUES (%s, %s)", (student_id, fact)
        )

    def facts(self, student_id, limit=10):
        rows = self._db.fetch_all(
            "SELECT fact FROM agent_facts WHERE student_id = %s ORDER BY id DESC LIMIT %s",
            (student_id, limit),
        )
        return [r["fact"] for r in rows]
