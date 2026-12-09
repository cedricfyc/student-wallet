import json

from StudentWallet.agent.state import AgentRuntime, AgentState
from StudentWallet.expansions.budget import BudgetExceeded, budget_message
from StudentWallet.tools.xml_parser import parse_tool_calls, strip_thinking


class AgentNodes:
    """Agent Nodes: share runtime across the application"""
    def __init__(self, runtime: AgentRuntime) -> None:
        self.rt = runtime

    def call_model_node(self, state: AgentState) -> AgentState:
        rt = self.rt
        turn_id = state["turn_id"]

        # 1) Budget gate: if no credits or too many steps -> stop before calling
        try:
            cost = rt.budget.charge_llm_call()
        except BudgetExceeded as error:
            return {"stop_reason": "budget", "final_response": budget_message(error, state),
                    "pending_calls": [], "retry": False}

        # 2) Ask the model
        try:
            raw = rt.llm.generate(rt.memory.short_term.messages())
        except Exception as error:
            return {"stop_reason": "error",
                    "final_response": f"Sorry, the language model failed: {error}",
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

        # 4) Plain text and no tool call: this is the final answer
        return {"pending_calls": [], "retry": False, "stop_reason": "answered",
                "final_response": parsed.text or "(The model returned an empty answer.)"}


    def run_tools_node(self, state: AgentState) -> AgentState:
        """Run tools, account for budget and log tool call"""
        rt = self.rt
        turn_id = state["turn_id"]
        tools_used = list(state.get("tools_used", []))
        # Create update that iteratively gets adjusted to current state
        update: AgentState = {"pending_calls": []}

        for call in state.get("pending_calls", []):
            spec = rt.registry.get(call.name)

            # Unknown tool: costs nothing, the model just gets an error back
            if spec is None:
                log_tool_into_context(turn_id, call.name, status="error",
                            payload={"error": f"unknown tool '{call.name}'."
                                     f"Available tools are: {', '.join(rt.registry.names())}"})
                continue

            # 1) Budget gate (does not charge yet)
            try:
                rt.budget.check_tool(spec.cost, spec.is_write)
            except BudgetExceeded as error:
                update["stop_reason"] = "budget"
                update["final_response"] = budget_message(error, state)
                break # skip all remaining calls this turn

            # 2) Human confirmation for risky tools. A "no" costs nothing.
            if spec.requires_confirmation and not rt._confirm(spec, call.arguments):
                log_tool_into_context(turn_id, spec.name, "cancelled",
                            {"message": "The user declined this action. Do not retry it."})
                continue

            # 3) Charge, log the call, execute.
            rt.budget.charge_tool(spec.name, spec.cost, spec.is_write)
            rt.memory.record_tool_call(turn_id, spec.name, call.arguments, spec.cost)
            tools_used.append(spec.name)
            status, payload = self._execute(spec.name, call.arguments)
            log_tool_into_context(turn_id, spec.name, status, payload)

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
        except ToolError as error:
            return "error", {"error": str(error)}
        except NotImplementedError:
            return "error", {"error": f"tool '{name}' is not implemented yet"}
        except Exception as error:  # bug or DB failure inside the tool
            return "error", {"error": f"{type(error).__name__}: {error}"}


    def _reply(self, turn_id: str, name: str, status: str, payload: dict) -> None:
        """Log a tool outcome and put it into the model's context (truncated)."""
        text = json.dumps(obj={"status": status, **payload}, default=str, ensure_ascii=False)
        limit = self.rt.settings.tool_result_max_chars
        if len(text) > limit:
            text = text[:limit] + f"... [truncated, {len(text) - limit} more characters]"
        self.rt.memory.record_tool_result(turn_id, name, status, text)


    def finalise_node(self, state: AgentState) -> AgentState:
        """Guarantee that `final_response` exists. Budget/error notices are
        written by the nodes above."""
        if state.get("final_response"):
            # Notices that did not come from the model must also enter the
            # context so the model "remembers" what happened next turn.
            if state.get("stop_reason") in ("budget", "error"):
                self.rt.memory.short_term.add("assistant", state["final_response"])
            return {}
        return {"final_response": "Sorry, I could not produce an answer.",
                "stop_reason": "error"}