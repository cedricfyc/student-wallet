"""LangGraph workflow: START -> call_model -> gate -> tools -> call_model -> END."""

from langgraph.graph import END, START, StateGraph

from StudentWallet.agent.nodes import AgentNodes
from StudentWallet.agent.routing import route_after_gate, route_after_model
from StudentWallet.agent.state import AgentState
from StudentWallet.common.config import Context, Settings
from StudentWallet.expansions.memory import PostgresLongTermMemory


def build_graph(
    model,
    tools: list,
    settings: Settings,
    memory: PostgresLongTermMemory,
    *,
    checkpointer,
):
    """Compile and return the stateful LangGraph workflow."""
    nodes = AgentNodes(model=model, memory=memory, settings=settings, tools=tools)

    workflow = StateGraph(AgentState, context_schema=Context)
    workflow.add_node("call_model", nodes.call_model_node)
    workflow.add_node("gate", nodes.gate_node)
    workflow.add_node("tools", nodes.tool_node())

    workflow.add_edge(START, "call_model")
    workflow.add_conditional_edges(
        "call_model", route_after_model, ["gate", "call_model", END]
    )
    workflow.add_conditional_edges(
        "gate", route_after_gate, ["tools", "call_model", END]
    )
    workflow.add_edge("tools", "call_model")

    return workflow.compile(checkpointer=checkpointer)