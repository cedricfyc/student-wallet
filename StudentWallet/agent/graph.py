from langgraph.graph import END, START, StateGraph
from StudentWallet.agent.state import AgentRuntime, AgentState
from StudentWallet.agent.nodes import AgentNodes
from StudentWallet.agent.routing import route_after_model, route_after_tools


def build_graph(runtime: AgentRuntime):
    """Create and compile the LangGraph graph (LangGraph is imported here only)."""
    nodes = AgentNodes(runtime)
    graph = StateGraph(AgentState)
    graph.add_node("call_model", nodes.call_model_node)
    graph.add_node("run_tools", nodes.run_tools_node)
    graph.add_node("finalise", nodes.finalise_node)

    graph.add_edge(START, "call_model")
    graph.add_conditional_edges(
        source="call_model", path=route_after_model,
        path_map={"run_tools": "run_tools", "call_model": "call_model", "finalize": "finalise"},
    )
    graph.add_conditional_edges(
        source="run_tools", path=route_after_tools,
        path_map={"call_model": "call_model", "finalise": "finalise"},
    )
    graph.add_edge("finalise", END)
    return graph.compile()