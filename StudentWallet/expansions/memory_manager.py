import uuid
from typing import Callable

from StudentWallet.expansions.enum import EventType
from StudentWallet.expansions.long_term_memory import PostgresEventStore
from StudentWallet.expansions.short_term_memory import ShortTermMemory


# ============================================================== common memory management
class MemoryManager:
    """What the graph uses. Combines both memory layers behind simple calls."""

    def __init__(
        self,
        store: PostgresEventStore,
        session_id: str,
        system_prompt: str,
        max_count_tokens: int,
        count_tokens: Callable[[str], int],
    ) -> None:
        self.store = store
        self.session_id = session_id
        self. short_term = ShortTermMemory(system_prompt=system_prompt,
                                            max_tokens=max_count_tokens, count_tokens=count_tokens)

    # ------------------------------------------------------------------ turns
    @staticmethod
    def new_turn_id() -> str:
        """Generate a unique string ID"""
        return str(uuid.uuid4())

    def restore_from_long_term(self, user_id: str, limit: int = 5) -> int:
        """Load the last 'limit' messages of the earlier chats. Returns how many."""
        rows = self.store.recent_exchanges(user_id=user_id, limit=limit)
        for row in rows:
            self.short_term.add(role=row["role"], content=row["content"],
                                # start counting turn once the user is querying
                                 turn_start=row["role"] == "user")
        return len(rows)

    # ------------------------------------------------------------------ logging
    def record_user_query(self, turn_id: str, text: str) -> None:
        self.store.log_event(session_id=self.session_id, turn_id=turn_id, event_type=EventType.USER_QUERY, payload={"content", text})
        self.short_term.add("user", text, turn_start=True)