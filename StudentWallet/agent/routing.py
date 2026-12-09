from langgraph.types import Send
from langchain_core.messages import AIMessage
from langgraph.graph import END

from studentwallet.agent.state import AgentState


def route_after_model(state: AgentState):
    return {"tools": "gate", "retry": "call_model"}.get(state["stop_reason"], END)

def route_after_gate(state: AgentState):
    if state["stop_reason"] != "tools":
        return END
    if not state["approved"]:
        return "call_model"
    # One Send per approved call so independent tools can run in parallel.
    return [Send("tools", {"messages": [AIMessage(content="", tool_calls=[call])]})
            for call in state["approved"]]