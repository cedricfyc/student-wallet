"""The LangGraph state machine - the agent's control loop.

        START
          |
          v
    +------------+   tool calls found    +-----------+
    | call_model | --------------------> | run_tools |
    +------------+ <-------------------- +-----------+
          |          (results go back          |
          |           into the context)        | budget exhausted
          | no tool call / budget / error      |
          v                                    v
       +----------+ <---------------------------+
       | finalize |
       +----------+
          |
          v
         END

Nodes (all methods of `AgentNodes`, so they can be unit-tested without LangGraph):

    call_model   charge budget -> ask the model -> parse XML tool calls
    run_tools    for each call: check budget -> (confirm with user) -> charge
                 -> execute -> log -> feed the result back to the model
    finalize     make sure there is a final answer to show the user

THE BUDGET IS ENFORCED HERE: no model call and no tool call happens without
passing through `AgentBudget` first (see budget_obsolete.py).

State fields (AgentState) are only the data that flows between nodes. The
long-lived objects (model, memory, budget, registry) live in `AgentRuntime`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, TypedDict

from studentwallet.budget import AgentBudget, BudgetExceeded
from studentwallet.config import Settings
from studentwallet.llm import ChatModel
from studentwallet.memory import MemoryManager
from studentwallet.tools.registry import ToolError, ToolRegistry, ToolSpec
from studentwallet.xml_parser import ToolCall, parse_tool_calls, strip_thinking

# Called before a tool with requires_confirmation=True runs.
# Receives the tool spec and the arguments; returns True to allow it.
ConfirmFn = Callable[[ToolSpec, dict], bool]


def deny_all(spec: ToolSpec, arguments: dict) -> bool:
    """Safe default: without an explicit confirmation hook, nothing risky runs."""
    return False


class AgentState(TypedDict, total=False):
    """Data passed from node to node during ONE user query ("turn")."""

    turn_id: str
    pending_calls: list[ToolCall]   # tool calls the model asked for
    retry: bool                     # model output was malformed; ask again
    tools_used: list[str]           # names of tools executed this turn
    stop_reason: str                # "answered" | "budget" | "error"
    final_response: str             # the text shown to the user


@dataclass
class AgentRuntime:
    """Long-lived objects shared by all nodes."""

    llm: ChatModel
    memory: MemoryManager
    budget: AgentBudget
    registry: ToolRegistry
    settings: Settings
    confirm: ConfirmFn = deny_all

    def tool_defaults(self) -> dict[str, Any]:
        """Arguments we fill in when the model forgets them."""
        return {"account_id": self.settings.account_id, "timezone": self.settings.timezone}


# =================================================================== the nodes
class AgentNodes:
    def __init__(self, runtime: AgentRuntime) -> None:
        self.rt = runtime

    # ------------------------------------------------------------- call_model
    def call_model(self, state: AgentState) -> AgentState:
        rt = self.rt
        turn_id = state["turn_id"]

        # 1) Budget gate: no credits (or too many steps) -> stop before calling.
        try:
            cost = rt.budget.charge_llm_call()
        except BudgetExceeded as exc:
            return {"stop_reason": "budget", "final_response": _budget_message(exc, state),
                    "pending_calls": [], "retry": False}

        # 2) Ask the model.
        try:
            raw = rt.llm.generate(rt.memory.short_term.messages())
        except Exception as exc:  # model crashed / out of memory / bad GGUF
            return {"stop_reason": "error",
                    "final_response": f"Sorry, the language model failed: {exc}",
                    "pending_calls": [], "retry": False}

        # 3) Parse. Reasoning (<think>) is removed before anything is stored.
        cleaned = strip_thinking(raw)
        parsed = parse_tool_calls(cleaned)
        rt.memory.record_model_output(turn_id, cleaned, cost)

        if parsed.calls:
            return {"pending_calls": parsed.calls, "retry": False}

        if parsed.errors:
            # Malformed tool call: tell the model what was wrong and let it try
            # again. The step limit in the budget prevents endless retries.
            rt.memory.add_feedback(
                "Your tool call could not be read: " + "; ".join(parsed.errors)
                + ". Use the exact <tool_call> format."
            )
            return {"pending_calls": [], "retry": True}

        # 4) Plain text and no tool call: this is the final answer.
        return {"pending_calls": [], "retry": False, "stop_reason": "answered",
                "final_response": parsed.text or "(The model returned an empty answer.)"}

    # -------------------------------------------------------------- run_tools
    def run_tools(self, state: AgentState) -> AgentState:
        rt = self.rt
        turn_id = state["turn_id"]
        tools_used = list(state.get("tools_used", []))
        update: AgentState = {"pending_calls": []}

        for call in state.get("pending_calls", []):
            spec = rt.registry.get(call.name)

            # Unknown tool: costs nothing, the model just gets an error back.
            if spec is None:
                self._reply(turn_id, call.name, "error",
                            {"error": f"unknown tool '{call.name}'. "
                                      f"Available tools: {', '.join(rt.registry.names())}"})
                continue

            # 1) Budget gate (does not charge yet).
            try:
                rt.budget.check_tool(spec.cost, spec.is_write)
            except BudgetExceeded as exc:
                update["stop_reason"] = "budget"
                update["final_response"] = _budget_message(exc, state)
                break  # skip all remaining calls this turn

            # 2) Human confirmation for risky tools. A "no" costs nothing.
            if spec.requires_confirmation and not rt.confirm(spec, call.arguments):
                self._reply(turn_id, spec.name, "cancelled",
                            {"message": "The student declined this action. Do not retry it."})
                continue

            # 3) Charge, log the call, execute.
            rt.budget.charge_tool(spec.name, spec.cost, spec.is_write)
            rt.memory.record_tool_call(turn_id, spec.name, call.arguments, spec.cost)
            tools_used.append(spec.name)
            status, payload = self._execute(spec.name, call.arguments)
            self._reply(turn_id, spec.name, status, payload)

        update["tools_used"] = tools_used
        return update

    def _execute(self, name: str, arguments: dict) -> tuple[str, dict]:
        """Run one tool and convert ANY outcome into a (status, payload) pair.

        Tool problems must never crash the agent; the model gets the error
        text and can explain it to the student or try again.
        """
        try:
            result = self.rt.registry.execute(name, arguments, self.rt.tool_defaults())
            return "ok", {"result": result}
        except ToolError as exc:
            return "error", {"error": str(exc)}
        except NotImplementedError:
            return "error", {"error": f"tool '{name}' is not implemented yet"}
        except Exception as exc:  # bug or DB failure inside the tool
            return "error", {"error": f"{type(exc).__name__}: {exc}"}

    def _reply(self, turn_id: str, name: str, status: str, payload: dict) -> None:
        """Log a tool outcome and put it into the model's context (truncated)."""
        text = json.dumps({"status": status, **payload}, default=str, ensure_ascii=False)
        limit = self.rt.settings.tool_result_max_chars
        if len(text) > limit:
            text = text[:limit] + f"... [truncated, {len(text) - limit} more characters]"
        self.rt.memory.record_tool_result(turn_id, name, status, text)

    # --------------------------------------------------------------- finalize
    def finalize(self, state: AgentState) -> AgentState:
        """Guarantee that `final_response` exists. Budget/error notices are
        written by the nodes above; here we only add a safety net."""
        if state.get("final_response"):
            # Notices that did not come from the model must also enter the
            # context so the model "remembers" what happened next turn.
            if state.get("stop_reason") in ("budget", "error"):
                self.rt.memory.short_term.add("assistant", state["final_response"])
            return {}
        return {"final_response": "Sorry, I could not produce an answer.",
                "stop_reason": "error"}


# =================================================================== routing
def route_after_model(state: AgentState) -> str:
    if state.get("stop_reason") in ("budget", "error"):
        return "finalize"
    if state.get("pending_calls"):
        return "run_tools"
    if state.get("retry"):
        return "call_model"
    return "finalize"


def route_after_tools(state: AgentState) -> str:
    return "finalize" if state.get("stop_reason") == "budget" else "call_model"


def _budget_message(exc: BudgetExceeded, state: AgentState) -> str:
    done = state.get("tools_used", [])
    what = f" Actions completed so far: {', '.join(done)}." if done else ""
    return (f"I had to stop because of my action budget: {exc}.{what} "
            "You can ask again to continue.")


# =================================================================== wiring
def build_graph(runtime: AgentRuntime):
    """Create and compile the LangGraph graph (LangGraph is imported here only)."""
    from langgraph.graph import END, START, StateGraph

    nodes = AgentNodes(runtime)
    graph = StateGraph(AgentState)
    graph.add_node("call_model", nodes.call_model)
    graph.add_node("run_tools", nodes.run_tools)
    graph.add_node("finalize", nodes.finalize)

    graph.add_edge(START, "call_model")
    graph.add_conditional_edges(
        "call_model", route_after_model,
        {"run_tools": "run_tools", "call_model": "call_model", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "run_tools", route_after_tools,
        {"call_model": "call_model", "finalize": "finalize"},
    )
    graph.add_edge("finalize", END)
    return graph.compile()
