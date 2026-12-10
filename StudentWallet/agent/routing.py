"""Conditional edge routers for the StudentWallet LangGraph workflow."""

from langchain_core.messages import AIMessage
from langgraph.graph import END
from langgraph.types import Send

from StudentWallet.agent.state import AgentState


def route_after_model(state: AgentState):
    """Route model output to gate (tool calls), call_model (XML retry), or END."""
    return {"tools": "gate", "retry": "call_model"}.get(state["stop_reason"], END)


def route_after_gate(state: AgentState):
    """Fan out approved calls in parallel via Send, or return to call_model/END."""
    if state["stop_reason"] != "tools":
        return END
    if not state["approved"]:
        return "call_model"
    return [
        Send("tools", {"messages": [AIMessage(content="", tool_calls=[call])]})
        for call in state["approved"]
    ]