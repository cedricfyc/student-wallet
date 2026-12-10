"""Long-term memory (audit event log + persistent student facts)."""

from __future__ import annotations

import json
from typing import Any

from StudentWallet.common.enum import EventType


class PostgresLongTermMemory:
    """PostgreSQL-backed long-term memory using ``PostgresqlDatabase``."""

    def __init__(self, db) -> None:
        self._db = db

    @staticmethod
    def _json(obj: Any):
        from psycopg.types.json import Jsonb

        return Jsonb(
            obj,
            dumps=lambda o: json.dumps(o, default=str, ensure_ascii=False),
        )

    @staticmethod
    def _event_name(event_type: EventType | str) -> str:
        return event_type.value if isinstance(event_type, EventType) else str(event_type)

    def start_session(self, student_id: str, policy: dict[str, Any]) -> str:
        row = self._db.fetch_one(
            "INSERT INTO agent_sessions (student_id, budget_policy) VALUES (%s, %s) RETURNING id",
            (student_id, self._json(policy)),
        )
        return str(row["id"])

    def end_session(self, session_id: str) -> None:
        self._db.execute(
            "UPDATE agent_sessions SET ended_at = now() WHERE id = %s",
            (session_id,),
        )

    def log_event(
        self,
        session_id: str,
        turn_id: str,
        event_type: EventType | str,
        payload: dict[str, Any],
        cost: int = 0,
    ) -> None:
        self._db.execute(
            "INSERT INTO agent_events (session_id, turn_id, event_type, payload, cost) "
            "VALUES (%s, %s, %s, %s, %s)",
            (session_id, turn_id, self._event_name(event_type), self._json(payload), cost),
        )

    def remember(self, student_id: str, fact: str) -> None:
        cleaned = fact.strip()
        if cleaned:
            self._db.execute(
                "INSERT INTO agent_facts (student_id, fact) VALUES (%s, %s)",
                (student_id, cleaned),
            )

    def facts(self, student_id: str, limit: int = 10) -> list[str]:
        rows = self._db.fetch_all(
            "SELECT fact FROM agent_facts WHERE student_id = %s ORDER BY id DESC LIMIT %s",
            (student_id, limit),
        )
        return [r["fact"] for r in rows]

    def recent_events(self, session_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Fetch the most recent audit events for a session."""
        return self._db.fetch_all(
            "SELECT id, turn_id, event_type, payload, cost, created_at "
            "FROM agent_events WHERE session_id = %s ORDER BY id DESC LIMIT %s",
            (session_id, limit),
        )