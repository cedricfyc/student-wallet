from StudentWallet.agent.state import AgentRuntime, AgentState


def route_after_model(state: AgentState) -> str:
    if state.get("pending_calls"):
        return "run_tools"
    if state.get("retry"):
        return "call_model"
    return END


def route_after_tools(state: AgentState) -> str:
    return END if state.get("stop_reason") == "budget" else "call_model"