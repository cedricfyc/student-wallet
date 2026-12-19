"""LangGraph state schema persisted per conversation thread by the checkpointer."""

import operator
from typing import Annotated

from langgraph.graph import MessagesState


class AgentState(MessagesState):
    """State saved by the checkpointer for every conversation thread."""

    turn_id: str
    stop_reason: str
    approved: list[dict]
    ledger: Annotated[list[dict], operator.add]