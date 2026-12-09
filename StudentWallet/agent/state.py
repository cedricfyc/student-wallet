from typing import Annotated
import operator
from langgraph.graph import MessagesState


class AgentState(MessagesState):
    """Saved by the checkpointer for every conversation thread."""
    turn_id: str
    stop_reason: str
    approved: list[dict]
    ledger: Annotated[list[dict], operator.add]
 