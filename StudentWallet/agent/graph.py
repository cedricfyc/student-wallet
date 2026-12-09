"""LangGraph workflow: model -> approval/budget gate -> tools -> model.

  * The CHECKPOINTER stores the conversation (messages + budget ledger).
  * `interrupt()` pauses the graph in `gate` to ask the user to approve risky
    tools; agent.py resumes it with the answer.
  * Our own LongTermMemory (memory.py) receives an audit event for every model
    call, tool call and tool result, and supplies remembered facts.

The graph contains no finance SQL: tools own that.
"""
from langgraph.graph import END, START, StateGraph

from studentwallet.agent.routing import route_after_model, route_after_gate
from studentwallet.agent.state import AgentState
from studentwallet.config import Context, Settings
from studentwallet.agent.llm import LlamaCppChatModel
from studentwallet.memory import LongTermMemory
from studentwallet.prompts import build_system_prompt
from studentwallet.tools.registry import render_compact
from studentwallet.agent.nodes import AgentNodes


def build_graph(memory: LongTermMemory, settings: Settings, tools: list, *, checkpointer):
    nodes = AgentNodes(memory=memory, settings=settings, tools=tools)

    # =================== NODES =================== #
    workflow = StateGraph(AgentState, context_schema=Context)
    workflow.add_node("call_model", nodes.call_model_node)
    workflow.add_node("gate", nodes.gate_node)
    workflow.add_node("tools", nodes.tool_node)

    # =================== EDGES =================== #
    workflow.add_edge(START, "call_model")
    workflow.add_conditional_edges("call_model", route_after_model, ["gate", "call_model", END])
    workflow.add_conditional_edges("gate", route_after_gate, ["tools", "call_model", END])
    workflow.add_edge("tools", "call_model")

    return workflow.compile(checkpointer=checkpointer)