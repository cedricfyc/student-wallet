"""Domain enumerations and default tool-cost mappings for StudentWallet.

All enums inherit from ``(str, Enum)`` so their values serialize cleanly to JSON,
PostgreSQL text columns, and LangGraph checkpoint payloads without custom encoders.
"""

import os
from enum import Enum
from typing import Any, TypedDict

from dotenv import load_dotenv

load_dotenv()


def _env_cost(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


class EventType(str, Enum):
    """Event types persisted in ``agent_events.event_type`` for auditing."""

    USER_QUERY = "user_query"
    MODEL_OUTPUT = "model_output"            # every raw model reply (incl. tool calls)
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    ASSISTANT_RESPONSE = "assistant_response"  # the final answer shown to the user
    BUDGET = "budget"
    ERROR = "error"


class ActionType(str, Enum):
    """Categories of budgeted actions tracked in the graph state ledger."""

    LLM = "llm"
    READ = "read"
    PLAN = "plan"
    WRITE = "write"


class ToolKind(str, Enum):
    """Operational risk/cost tier assigned to each decorated agent tool."""

    READ = "read"
    PLAN = "plan"
    WRITE = "write"


# Default credit cost per tool invocation when @agent_tool(..., cost=None).
default_cost: dict[ToolKind, int] = {
    ToolKind.READ: _env_cost("READ_TOOL_COST", 1),
    ToolKind.PLAN: _env_cost("PLAN_TOOL_COST", 3),
    ToolKind.WRITE: _env_cost("WRITE_TOOL_COST", 5),
}


class ToolCall(TypedDict):
    """LangChain-compatible tool call dict consumed by ``AIMessage`` and ``ToolNode``."""

    id: str
    name: str
    args: dict[str, Any]
    type: str


EXPENSE_CATEGORIES: tuple[str, ...] = (
    "housing",
    "food",
    "transport",
    "utilities",
    "subscriptions",
    "books",
    "education",
    "health",
    "entertainment",
    "clothing",
    "other",
)


def validate_expense_category(category: str) -> str:
    """Normalize and validate an expense category against EXPENSE_CATEGORIES."""
    normalized = (category or "").strip().lower()
    if normalized not in EXPENSE_CATEGORIES:
        allowed = ", ".join(EXPENSE_CATEGORIES)
        raise ValueError(
            f"Invalid expense category {category!r}. "
            f"You MUST choose one of: {allowed}."
        )
    return normalized