from typing import TypedDict
from dataclasses import dataclass


class AgentState(TypedDict, total=False):
    """Data passed from node to node during ONE user query ("turn")."""
    turn_id: str
    pending_calls: list[ToolCall]       # tool calls the model asked for
    retry: bool                         # model output was malformed; ask again
    tools_used: list[str]               # names of tools executed this turn
    stop_reason: str                    # "answered" | "budget" | "error"
    final_response: str                 # the text shown to the user

@dataclass
class AgentRuntime:
    """Long-lived objects shared by all nodes"""
    llm: ChatModel
    memory: MemoryManager
    budget: AgentBudget
    registry: ToolRegistry
    settings: Settings