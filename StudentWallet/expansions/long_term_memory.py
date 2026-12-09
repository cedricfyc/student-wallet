import json
from typing import Any
from psycopg.types.json import Jsonb

from StudentWallet.expansions.enum import EventType


# =============================================================== long-term store
class PostgresEventStore:
    """Persists events in the `agent_sessions` and `agent_events` tables."""

    def __init__(self, db) -> None:
        self.database = db

    def start_session(self, user_id: int, budget_policy: dict[str, Any]) -> str:
        """
        Append current session information into DB

        :returns:
            user_id: ID of the user
            budget_policy: Budget policy of current session
        """
        row = self.database.fetch_one(
            "INSERT INTO agent_sessions (user_id, budget_policy) "
                        "VALUES (%s, %s) RETURNING id",
                        (user_id, Jsonb(budget_policy)),
                    )
        return str(row["id"])

    def log_event(self, session_id: str, turn_id: str, event_type: EventType, payload: dict[str, Any], cost: int=0) -> None:
        """
        Append event information into DB

        :returns:
            session_id: ID of the session
            turn_id: ID of the turn
            event_type: Type of event
            payload: Dict of content to store
            cost: Optional cost to event
        """
        self.database.execute(
            "INSERT INTO agent_events (session_id, turn_id, event_type, payload, cost) "
            "VALUES (%s, %s, %s, %s, %s)",
            (session_id, turn_id, event_type.value, Jsonb(payload, dumps=lambda o: json.dumps(o, default=str)), cost),
        )

    def recent_exchanges(self, user_id: int, limit: int) -> list[dict[str, str]]:
        """
        Retrieve recent exchanges from DB

        :returns:
            user_id: ID of the user
            limit: Maximum number of entries to retrieve
        """
        rows = self.database.fetch_all(
            "SELECT e.event_type, e.payload->>'content' AS content "
            "FROM agent_events e JOIN agent_sessions s ON s.id = e.session_id "
            "WHERE s.user_id = %s AND e.event_type IN (%s, %s) "
            "ORDER BY e.id DESC LIMIT %s",
            (user_id, EventType.USER_QUERY, EventType.ASSISTANT_RESPONSE, limit),
        )
        rows.reverse()  # oldest first
        return [
            {"role": "user" if r["event_type"] == EventType.USER_QUERY else "assistant",
                "content": r["content"] or ""}
            for r in rows
        ]