"""Tests the agent's control loop WITHOUT LangGraph, a GGUF model or PostgreSQL.

`run_turn` below walks the same nodes and routing functions that graph.build_graph
wires into LangGraph, so what is tested here is the real logic.
"""

from studentwallet.budget import AgentBudget, BudgetPolicy
from studentwallet.config import Settings
from studentwallet.graph import (
    AgentNodes, AgentRuntime, route_after_model, route_after_tools,
)
from studentwallet.llm import ScriptedChatModel
from studentwallet.memory import InMemoryEventStore, MemoryManager
from studentwallet.tools.registry import ToolKind, ToolRegistry, tool


def call(name, **args):
    inner = "".join(f"<{k}>{v}</{k}>" for k, v in args.items())
    return f"<tool_call><name>{name}</name><arguments>{inner}</arguments></tool_call>"


def build(replies, policy=None, confirm=None):
    reg = ToolRegistry()
    log = []

    @tool(ToolKind.READ, registry=reg)
    def lookup(account_id: int):
        """Look something up.

        Args:
            account_id: account.
        """
        return {"account_id": account_id}

    @tool(ToolKind.WRITE, requires_confirmation=True, registry=reg)
    def wipe(transaction_id: int):
        """Dangerous write.

        Args:
            transaction_id: id.
        """
        log.append(transaction_id)
        return {"done": True}

    @tool(ToolKind.READ, registry=reg)
    def broken():
        """Not implemented yet."""
        raise NotImplementedError

    settings = Settings.from_env()
    store = InMemoryEventStore()
    model = ScriptedChatModel(replies)
    memory = MemoryManager(store, "sess", "SYS", 4000, model.count_tokens)
    kwargs = {"confirm": confirm} if confirm else {}
    rt = AgentRuntime(model, memory, AgentBudget(policy or BudgetPolicy()), reg, settings, **kwargs)
    return rt, store, model, log


def run_turn(rt, text):
    """Manual equivalent of the compiled LangGraph graph."""
    nodes = AgentNodes(rt)
    rt.budget.start_turn()
    turn = rt.memory.new_turn_id()
    rt.memory.record_user_query(turn, text)
    state = {"turn_id": turn, "pending_calls": [], "tools_used": [], "retry": False}
    step = "call_model"
    while True:
        if step == "call_model":
            state.update(nodes.call_model(state))
            step = route_after_model(state)
        elif step == "run_tools":
            state.update(nodes.run_tools(state))
            step = route_after_tools(state)
        else:
            state.update(nodes.finalize(state))
            return state


def test_tool_then_answer_and_logging():
    rt, store, model, _ = build([call("lookup"), "Done: account 1."])
    state = run_turn(rt, "show me")
    assert state["final_response"] == "Done: account 1."
    assert state["tools_used"] == ["lookup"]
    kinds = [e["event_type"] for e in store.events]
    assert kinds == ["user_query", "model_output", "tool_call", "tool_result", "model_output"]
    # default account_id was injected and the result reached the model
    assert '"account_id": 1' in model.calls[1][-1]["content"]
    assert rt.budget.turn_spent == 1 + 1 + 1          # 2 model calls + 1 read


def test_stub_tool_error_is_reported_not_raised():
    rt, _, model, _ = build([call("broken"), "It is not ready."])
    state = run_turn(rt, "x")
    assert state["final_response"] == "It is not ready."
    assert "not implemented yet" in model.calls[1][-1]["content"]


def test_unknown_tool_is_free_and_reported():
    rt, _, model, _ = build([call("hack_the_bank"), "ok"])
    run_turn(rt, "x")
    assert "unknown tool" in model.calls[1][-1]["content"]
    assert rt.budget.turn_spent == 2                  # only the two model calls


def test_write_needs_confirmation_default_denies():
    rt, _, model, log = build([call("wipe", transaction_id=5), "cancelled"])
    run_turn(rt, "delete 5")
    assert log == []                                   # never executed
    assert "declined" in model.calls[1][-1]["content"]
    assert rt.budget.turn_spent == 2                   # a declined action costs nothing


def test_write_runs_when_confirmed():
    rt, _, _, log = build([call("wipe", transaction_id=5), "deleted"], confirm=lambda s, a: True)
    run_turn(rt, "delete 5")
    assert log == [5]
    assert rt.budget.writes_this_turn == 1


def test_budget_stops_runaway_loop():
    # the model keeps calling tools forever; the budget must end the turn
    policy = BudgetPolicy(turn_limit=100, max_steps_per_turn=4)
    rt, store, _, _ = build([call("lookup")], policy=policy)
    state = run_turn(rt, "loop")
    assert state["stop_reason"] == "budget"
    assert "budget" in state["final_response"]
    assert len(state["tools_used"]) == 4


def test_write_cap_blocks_extra_writes():
    policy = BudgetPolicy(max_writes_per_turn=1, turn_limit=100)
    rt, _, _, log = build(
        [call("wipe", transaction_id=1) + call("wipe", transaction_id=2), "x"],
        policy=policy, confirm=lambda s, a: True,
    )
    state = run_turn(rt, "delete both")
    assert log == [1]
    assert state["stop_reason"] == "budget"


def test_malformed_call_gets_one_more_chance():
    rt, _, model, _ = build(["<tool_call>{oops}</tool_call>", "Sorry, plain answer."])
    state = run_turn(rt, "x")
    assert state["final_response"] == "Sorry, plain answer."
    assert "could not be read" in model.calls[1][-1]["content"]
