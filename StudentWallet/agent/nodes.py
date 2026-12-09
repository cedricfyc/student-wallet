from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage, trim_messages
from langgraph.runtime import Runtime
from langgraph.prebuilt import ToolNode
from zoneinfo import ZoneInfo
from datetime import datetime
import json

from studentwallet.memory import ERROR, MODEL_OUTPUT, TOOL_CALL, TOOL_RESULT, LongTermMemory
from studentwallet.config import Context, Settings
from studentwallet.budget import BudgetExceeded, tools_used, charge
from studentwallet.state import AgentState
from StudentWallet.agent.llm import LlamaCppChatModel
from studentwallet.prompts import build_system_prompt
from studentwallet.tools.agent_tool import render_compact
from studentwallet.xml_parser import parse_tool_calls
from langgraph.types import interrupt


class AgentNodes():
    
    def __init__(self, memory: LongTermMemory, settings: Settings, tools: list) -> AgentNodes:

        ini_model = LlamaCppChatModel(settings=settings)
        self.model = ini_model.load_chat_model()
        self.counter = ini_model.make_token_counter()
        self.memory = memory
        self.settings = settings
        self.tools = tools
        self.system_prompt = build_system_prompt(render_compact(tools), settings)

    # ================================ CALL MODEL ================================ #
    def call_model_node(self, state: AgentState, runtime: Runtime[Context]) -> AgentState:
        """
        Model node: Processes user queries and has tool calls parsed, else returns errors.
        """
        context = runtime.context
        self._log_new_tool_results(context, state)

        llm_cost = context.budget_policy.llm_cost
        try:
            entries = self._charge_actions(state, context, [("llm_call", llm_cost, "llm")])
        except BudgetExceeded as error:
            return self._stop_for_budget(context, state, error)

        # Remembered facts come from long-term memory
        facts = self.memory.facts(context.student_id)
        memory_text = "\n\nRemembered facts:\n- " + "\n- ".join(facts) if facts else ""
        # Date is computed per call: a resumed thread can live for days.
        today = datetime.now(ZoneInfo(self.settings.timezone)).strftime("%A %Y-%m-%d")
        system_message = SystemMessage(f"{self.system_prompt}\n\nToday is {today} ({self.settings.timezone})."
                                        + memory_text)

        available_tokens = self.settings.n_ctx - self.settings.max_new_tokens - self.counter([system_message])
        if available_tokens < 128:
            return {"ledger": entries, "stop_reason": "error", "messages": [AIMessage(
                "Configured context window is too small for system prompt and response." \
                " Increase N_CTX or reduce MAX_NEW_TOKENS from config file.")]}

        window = trim_messages(state["messages"], strategy="last", start_on="human",
                                       max_tokens=available_tokens, token_counter=self.counter)

        if not window:
                    return {"ledger": entries, "stop_reason": "error", "messages": [AIMessage(
                        "Your message does not fit in the configured context window. "
                        "Shorten it or increase N_CTX.")]}
        try:
            response = self.model.invoke([system_message,
                                        *self._model_view(window, self.settings.tool_result_max_chars)])
        except Exception as exc:
            # Log error in long term memory
            self._log(context, state, ERROR, {"where": "model", "type": type(exc).__name__,
                                            "message": str(exc)}, llm_cost)
            return {"ledger": entries, "stop_reason": "error", "messages": [AIMessage(
                "Language model call failed. Check model configuration and application logs.")]}

        content = response.content
        raw_text = content if isinstance(content, str) else str(content)
        parsed = parse_tool_calls(raw_text)

        # Parse tool calls accordingly
        if parsed.calls:
            self._log(context, state, MODEL_OUTPUT, {"content": parsed.raw, "outcome": "tool_calls"}, llm_cost)
            return {"ledger": entries, "stop_reason": "tools",
                    "messages": [AIMessage(content=parsed.raw, tool_calls=parsed.calls)]}

        # In case of errors when parsing tool calls, log as well
        if parsed.errors:
            self._log(context, state, MODEL_OUTPUT, {"content": parsed.raw, "outcome": "format_error"}, llm_cost)
            return {"ledger": entries, "stop_reason": "retry", "messages": [
                AIMessage(content=parsed.raw),
                HumanMessage("<tool_response>\nTool-call format error: " + "; ".join(parsed.errors)
                                + ". Use the documented <function> format.\n</tool_response>"),
            ]}

        # If no tool calls remain, respond with final answer.
        self._log(context, state, MODEL_OUTPUT, {"content": raw_text, "outcome": "answer"}, llm_cost)
        return {"ledger": entries, "stop_reason": "answered",
                "messages": [AIMessage(parsed.text or "I could not produce a response.")]}


    def _model_view(messages, max_tool_chars: int):
        """Truncate tool output sent to the model (the checkpoint keeps the full text)."""
        visible = []
        for message in messages:
            if isinstance(message, ToolMessage):
                body = str(message.content)
                if len(body) > max_tool_chars:
                    body = body[:max_tool_chars] + f"... [truncated; original length {len(body)}]"
                visible.append(HumanMessage(
                    f'<tool_response name="{message.name}">\n{body}\n</tool_response>'
                ))
            elif isinstance(message, AIMessage) and message.tool_calls:
                # The model wrote the XML itself; show it as plain text, not as
                # structured tool_calls (llama.cpp chat templates may choke on those).
                visible.append(AIMessage(content=str(message.content)))
            else:
                visible.append(message)
        return visible

    # ================================ GATE ================================ #

    def gate_node(self, state: AgentState, runtime: Runtime[Context]):
        context = runtime.context
        calls = state["messages"][-1].tool_calls

        # The whole batch must fit the budget before we ask the user anything.
        try:
            self._charge_actions(state, context, self._planned_tool_costs(calls))
        except BudgetExceeded as exc:
            return self._stop_for_budget(context, state, exc, calls)

        # NOTE: on resume LangGraph re-runs this node from the top; interrupt()
        # then returns the saved answers. So keep everything before the
        # interrupts free of side effects (no logging, no charging).

        by_name = {tool.name: tool for tool in self.tools}

        approved, declined = [], []
        for call in calls:
            tool = by_name.get(call["name"])
            meta = tool.metadata if tool is not None else None
            # Check if tool requires confirmation
            if meta and meta.get("confirm", False):
                allowed = interrupt({"tool": call["name"], "args": call["args"],
                                                     "kind": meta["kind"], "cost": meta["cost"]})
                if not allowed:
                    declined.append(call)
                    continue
            approved.append(call)

        # Declined calls cost nothing. Approved ones are charged and logged.
        entries = self._charge_actions(state, context, self._planned_tool_costs(approved))
        for call in approved:
            tool = by_name.get(call["name"])
            self._log(context, state, TOOL_CALL, {"name": call["name"], "args": call["args"]},
                tool.metadata["cost"] if tool is not None else 0)

        cancelled = [
            ToolMessage(json.dumps({"status": "cancelled",
                                    "message": "User declined this operation. Do not retry it."}),
                        tool_call_id=call["id"], name=call["name"])
            for call in declined
        ]
        return {"ledger": entries, "approved": approved, "stop_reason": "tools",
                "messages": cancelled}


    def tool_node(self):
        return ToolNode(self.tools, handle_tool_errors=True)

        # ================================ INTERNALS ================================ #

    def _charge_actions(self, state, context: Context, actions):
            return charge(state.get("ledger", []), context.policy,
                            state["turn_id"], context.session_id, actions)
    
    def _planned_tool_costs(self, calls):
        planned = []
        for call in calls:
            tool = self._by_name.get(call["name"])
            if tool is not None:   # unknown tool names: ToolNode returns an error message
                planned.append((f"tool:{call['name']}", tool.metadata["cost"], tool.metadata["kind"]))
        return planned

    def _log(self, context: Context, state, event_type, payload, cost=0):
        self.memory.log_event(context.session_id, state["turn_id"], event_type, payload, cost)

    def _log_new_tool_results(self, context: Context, state):
        """Tool messages after the last AI message are new: write them to the audit log."""
        new = []
        for message in reversed(state["messages"]):
            if not isinstance(message, ToolMessage):
                break
            new.append(message)
        for message in reversed(new):
            self._log(context, state, TOOL_RESULT, {"name": message.name, "content": str(message.content)})

    def _stop_for_budget(self, context: Context, state, exc, skipped=()):
        message = self._budget_message(exc, tools_used(state.get("ledger", []), state["turn_id"]))
        skipped_messages = [
            ToolMessage(json.dumps({"status": "skipped", "reason": "action budget"}),
                        tool_call_id=call["id"], name=call["name"])
            for call in skipped
        ]
        return {"messages": [*skipped_messages, AIMessage(message)], "stop_reason": "budget"}

    def _budget_message(self, exc: BudgetExceeded, completed: list[str]) -> str:
        suffix = f" Completed tool calls: {', '.join(completed)}." if completed else ""
        return f"Action budget reached: {exc}.{suffix} Submit another request to continue."