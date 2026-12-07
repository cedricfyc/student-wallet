from langgraph.graph import END, START, StateGraph
from StudentWallet.agent.nodes import AgentNodes


def build_graph(runtime: AgentRuntime):
    """Create and compile the LangGraph graph."""
    nodes = AgentNodes(runtime)
    graph = StateGraph(runtime)
    graph.add_node("call_model", nodes.call_model)
    graph.add_node("run_tools", nodes.run_tools)

    graph.add_edge(START, "call_model")
    graph.add_conditional_edges(
        "call_model", route_after_model,
        {"run_tools": "run_tools", "call_model": "call_model"},
    )
    graph.add_conditional_edges(
        "run_tools", route_after_tools,
        {"call_model": "call_model", "finalize": "finalize"},
    )
    return graph.compile()