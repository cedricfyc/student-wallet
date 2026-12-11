"""Domain enumerations and default tool-cost mappings for StudentWallet.

All enums inherit from ``(str, Enum)`` so their values serialize cleanly to JSON,
PostgreSQL text columns, and LangGraph checkpoint payloads without custom encoders.
"""

from enum import Enum
from typing import TypedDict, Any

from StudentWallet.common.config import Settings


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
# Retrieved from .env file through configs script
default_cost: dict[ToolKind, int] = {
    ToolKind.READ: Settings.read_tool_cost,
    ToolKind.PLAN: Settings.plan_tool_cost,
    ToolKind.WRITE: Settings.write_tool_cost,
}


class ToolCall(TypedDict):
    """LangChain-compatible tool call dict consumed by ``AIMessage`` and ``ToolNode``."""

    id: str
    name: str
    args: dict[str, Any]
    type: str