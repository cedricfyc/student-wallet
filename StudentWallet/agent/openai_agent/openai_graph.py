"""LangGraph workflow for optional OpenAI native-tool-calling path."""

from __future__ import annotations

from typing import Optional

from langgraph.graph import END, START, StateGraph

from StudentWallet.agent.nodes import EventCallback
from StudentWallet.agent.openai_agent.openai_llm import OpenAIChatModel
from StudentWallet.agent.openai_agent.openai_nodes import OpenAIAgentNodes
from StudentWallet.agent.routing import route_after_gate, route_after_model
from StudentWallet.agent.state import AgentState
from StudentWallet.common.config import Context, Settings
from StudentWallet.expansions.memory import PostgresLongTermMemory


def build_openai_graph(
    model: OpenAIChatModel,
    tools: list,
    settings: Settings,
    memory: PostgresLongTermMemory,
    *,
    checkpointer=None,
    on_event: Optional[EventCallback] = None,
):
    """Compile and return OpenAI LangGraph workflow using native tool calling."""
    nodes = OpenAIAgentNodes(
        model=model,
        memory=memory,
        settings=settings,
        tools=tools,
        on_event=on_event,
    )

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