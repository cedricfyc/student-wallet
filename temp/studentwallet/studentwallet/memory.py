"""Agent memory: short-term (context window) and long-term (PostgreSQL).

SHORT-TERM MEMORY  (class ShortTermMemory)
    The list of chat messages that is sent to the model on every call. It is
    limited by a token budget; when it overflows, the OLDEST WHOLE TURNS are
    dropped (a turn = a user query plus everything the agent did to answer it).
    The system prompt is always kept.

LONG-TERM MEMORY  (class EventStore and its implementations)
    An append-only log in PostgreSQL (table `agent_events`) of everything
    that happens: user queries, raw model outputs, every tool call, every tool
    result, final responses and the budget status. Nothing is ever deleted.
    On start-up with `--resume`, the last few user/assistant exchanges are
    loaded back into short-term memory so the agent remembers earlier chats.

`MemoryManager` is the single object the graph talks to: one `record_*` call
both logs to long-term storage AND updates the context window when needed.
"""

from __future__ import annotations

import json
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Optional

# ---- Event types stored in agent_events.event_type (keep in sync with schema.sql)
USER_QUERY = "user_query"
MODEL_OUTPUT = "model_output"          # every raw model reply (incl. tool calls)
TOOL_CALL = "tool_call"
TOOL_RESULT = "tool_result"
ASSISTANT_RESPONSE = "assistant_response"   # the final answer shown to the user
BUDGET = "budget"


# =============================================================== long-term store
class EventStore(ABC):
    """Where long-term memory lives. Swap implementations freely."""

    @abstractmethod
    def start_session(self, student_id: int, budget_policy: dict[str, Any]) -> str:
        """Create a session and return its id."""

    @abstractmethod
    def log_event(
        self,
        session_id: str,
        turn_id: Optional[str],
        event_type: str,
        payload: dict[str, Any],
        cost: int = 0,
    ) -> None:
        """Append one event."""

    @abstractmethod
    def recent_exchanges(self, student_id: int, limit: int) -> list[dict[str, str]]:
        """Last `limit` user/assistant messages (oldest first) as
        [{"role": "user"|"assistant", "content": "..."}], across all sessions."""


class InMemoryEventStore(EventStore):
    """Keeps events in a Python list. For tests and `--no-db` runs (not persistent)."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def start_session(self, student_id: int, budget_policy: dict[str, Any]) -> str:
        return str(uuid.uuid4())

    def log_event(self, session_id, turn_id, event_type, payload, cost=0) -> None:
        self.events.append(
            {"session_id": session_id, "turn_id": turn_id, "event_type": event_type,
             "payload": payload, "cost": cost}
        )

    def recent_exchanges(self, student_id: int, limit: int) -> list[dict[str, str]]:
        wanted = {USER_QUERY: "user", ASSISTANT_RESPONSE: "assistant"}
        rows = [
            {"role": wanted[e["event_type"]], "content": e["payload"]["content"]}
            for e in self.events if e["event_type"] in wanted
        ]
        return rows[-limit:]


class PostgresEventStore(EventStore):
    """Persists events in the `agent_sessions` and `agent_events` tables."""

    def __init__(self, db) -> None:  # db: studentwallet.database.Database
        self._db = db

    def start_session(self, student_id: int, budget_policy: dict[str, Any]) -> str:
        from psycopg.types.json import Jsonb

        row = self._db.fetch_one(
            "INSERT INTO agent_sessions (student_id, budget_policy) "
            "VALUES (%s, %s) RETURNING id",
            (student_id, Jsonb(budget_policy)),
        )
        return str(row["id"])

    def log_event(self, session_id, turn_id, event_type, payload, cost=0) -> None:
        from psycopg.types.json import Jsonb

        self._db.execute(
            "INSERT INTO agent_events (session_id, turn_id, event_type, payload, cost) "
            "VALUES (%s, %s, %s, %s, %s)",
            (session_id, turn_id, event_type, Jsonb(payload, dumps=lambda o: json.dumps(o, default=str)), cost),
        )

    def recent_exchanges(self, student_id: int, limit: int) -> list[dict[str, str]]:
        rows = self._db.fetch_all(
            "SELECT e.event_type, e.payload->>'content' AS content "
            "FROM agent_events e JOIN agent_sessions s ON s.id = e.session_id "
            "WHERE s.student_id = %s AND e.event_type IN (%s, %s) "
            "ORDER BY e.id DESC LIMIT %s",
            (student_id, USER_QUERY, ASSISTANT_RESPONSE, limit),
        )
        rows.reverse()  # oldest first
        return [
            {"role": "user" if r["event_type"] == USER_QUERY else "assistant",
             "content": r["content"] or ""}
            for r in rows
        ]


# ============================================================== short-term memory
@dataclass
class _Message:
    role: str
    content: str
    tokens: int
    turn_start: bool   # True for a real user query (a boundary we can trim at)


class ShortTermMemory:
    """The context window: system prompt + as many recent messages as fit."""

    def __init__(
        self,
        system_prompt: str,
        max_tokens: int,
        count_tokens: Callable[[str], int],
    ) -> None:
        self._system = _Message("system", system_prompt, count_tokens(system_prompt), False)
        self._history: list[_Message] = []
        self._max_tokens = max_tokens
        self._count = count_tokens

    def add(self, role: str, content: str, turn_start: bool = False) -> None:
        self._history.append(_Message(role, content, self._count(content) + 4, turn_start))
        self._trim()

    def messages(self) -> list[dict[str, str]]:
        """Messages in the format expected by the chat model."""
        return [{"role": m.role, "content": m.content} for m in [self._system, *self._history]]

    def total_tokens(self) -> int:
        return self._system.tokens + sum(m.tokens for m in self._history)

    def _trim(self) -> None:
        """Drop the oldest whole turns until everything fits."""
        while self.total_tokens() > self._max_tokens and len(self._history) > 1:
            next_turn = next(
                (i for i in range(1, len(self._history)) if self._history[i].turn_start),
                None,
            )
            if next_turn is None:
                # Only one (very long) turn is left: drop its oldest message.
                self._history.pop(0)
            else:
                del self._history[:next_turn]


# ================================================================== the facade
class MemoryManager:
    """What the graph uses. Combines both memory layers behind simple calls."""

    def __init__(
        self,
        store: EventStore,
        session_id: str,
        system_prompt: str,
        max_context_tokens: int,
        count_tokens: Callable[[str], int],
    ) -> None:
        self.store = store
        self.session_id = session_id
        self.short_term = ShortTermMemory(system_prompt, max_context_tokens, count_tokens)

    # ------------------------------------------------------------------ turns
    @staticmethod
    def new_turn_id() -> str:
        return str(uuid.uuid4())

    def restore_from_long_term(self, student_id: int, limit: int = 6) -> int:
        """Load the last `limit` messages of earlier chats. Returns how many."""
        rows = self.store.recent_exchanges(student_id, limit)
        for row in rows:
            self.short_term.add(row["role"], row["content"], turn_start=row["role"] == "user")
        return len(rows)

    # --------------------------------------------------------------- recorders
    def record_user_query(self, turn_id: str, text: str) -> None:
        self.store.log_event(self.session_id, turn_id, USER_QUERY, {"content": text})
        self.short_term.add("user", text, turn_start=True)

    def record_model_output(self, turn_id: str, text: str, cost: int) -> None:
        self.store.log_event(self.session_id, turn_id, MODEL_OUTPUT, {"content": text}, cost)
        self.short_term.add("assistant", text)

    def record_tool_call(self, turn_id: str, name: str, arguments: dict, cost: int) -> None:
        self.store.log_event(
            self.session_id, turn_id, TOOL_CALL, {"name": name, "arguments": arguments}, cost
        )

    def record_tool_result(self, turn_id: str, name: str, status: str, result_text: str) -> None:
        """Log the (already truncated) result AND show it to the model."""
        self.store.log_event(
            self.session_id, turn_id, TOOL_RESULT,
            {"name": name, "status": status, "content": result_text},
        )
        self.short_term.add(
            "user", f"<tool_response name=\"{name}\">\n{result_text}\n</tool_response>"
        )

    def add_feedback(self, text: str) -> None:
        """Tell the model about a problem (e.g. malformed tool call). Context only."""
        self.short_term.add("user", f"<tool_response>\n{text}\n</tool_response>")

    def record_final_response(self, turn_id: str, text: str, in_context: bool = False) -> None:
        """Log the answer shown to the user. `in_context` is True only when the
        answer did NOT come from the model (e.g. the budget-exhausted notice)."""
        self.store.log_event(self.session_id, turn_id, ASSISTANT_RESPONSE, {"content": text})
        if in_context:
            self.short_term.add("assistant", text)

    def record_budget(self, turn_id: str, summary: dict[str, Any]) -> None:
        self.store.log_event(self.session_id, turn_id, BUDGET, summary)
