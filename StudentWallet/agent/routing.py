from StudentWallet.agent.state import AgentState


def route_after_model(state: AgentState) -> str:
    if state.get("stop_reason") in ("budget", "error"):
        return "finalise"
    if state.get("pending_calls"):
        return "run_tools"
    if state.get("retry"):
        return "call_model"
    return "finalise"


def route_after_tools(state: AgentState) -> str:
    return "finalise" if state.get("stop_reason") == "budget" else "call_model"