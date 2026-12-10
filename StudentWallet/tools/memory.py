"""Long-term memory, implemented by hand on top of PostgreSQL.

LangGraph's checkpointer keeps the CONVERSATION (messages, budget ledger).
This module keeps what must outlive a conversation or be queryable with SQL:

    1. an append-only EVENT LOG: every user query, model call, tool call,
       tool result, final answer and budget summary (table agent_events);
    2. FACTS about the student that are injected into the system prompt
       (table agent_facts), e.g. "monthly budget is 400 EUR".
"""

from typing import Any, Optional
import json
from psycopg.types.json import Jsonb

from StudentWallet.common.enum import EventType


class PostgresLongTermMemory():
    """Uses studentwallet.database.Database (one short transaction per call)."""

    def __init__(self, db) -> None:
        self.db = db

    @staticmethod
    def _json(obj):
        return Jsonb(obj, dumps=lambda o: json.dumps(o, default=str, ensure_ascii=False)) 

    def start_session(self, student_id: str, policy: dict[str, Any]) -> str:  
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