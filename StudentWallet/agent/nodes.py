"""LangGraph node implementations: ``call_model``, ``gate``, and ``tools``."""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    trim_messages,
)
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from StudentWallet.agent.llm import LlamaCppChatModel, make_token_counter
from StudentWallet.agent.prompts import build_system_prompt
from StudentWallet.agent.state import AgentState
from StudentWallet.common.config import Context, Settings
from StudentWallet.common.enum import ActionType, EventType
from StudentWallet.expansions.budget import BudgetExceeded, charge, tools_used
from StudentWallet.expansions.memory import PostgresLongTermMemory
from StudentWallet.tools.agent_tool import render_compact
from StudentWallet.tools.xml_parser import parse_tool_calls


class AgentNodes:
    """Encapsulates the three graph nodes and their shared dependencies."""

    def __init__(
        self,
        memory: PostgresLongTermMemory,
        settings: Settings,
        tools: list,
        model=None,
    ) -> None:
        if model is None:
            model = LlamaCppChatModel(settings=settings).load_chat_model()
        self.model = model
        self.counter = make_token_counter(self.model)
        self.memory = memory
        self.settings = settings
        self.tools = list(tools)
        self._by_name = {tool.name: tool for tool in self.tools}
        self.system_prompt = build_system_prompt(render_compact(self.tools), settings)

    # ================================ CALL MODEL ================================ #
    def call_model_node(self, state: AgentState, runtime: Runtime[Context]) -> dict:
        """Enforce LLM budget, trim context window, invoke model, parse XML tool calls."""
        context = runtime.context
        self._log_new_tool_results(context, state)

        llm_cost = context.policy.llm_call_cost
        try:
            entries = self._charge_actions(
                state, context, [("llm_call", llm_cost, ActionType.LLM)]
            )
        except BudgetExceeded as error:
            return self._stop_for_budget(context, state, error)

        facts = self.memory.facts(context.student_id)
        memory_text = "\n\nRemembered facts:\n- " + "\n- ".join(facts) if facts else ""

        # Date is computed per call because a resumed thread can live for days.
        today = datetime.now(ZoneInfo(self.settings.timezone)).strftime("%A %Y-%m-%d")
        system_message = SystemMessage(
            f"{self.system_prompt}\n\nToday is {today} ({self.settings.timezone})."
            + memory_text
        )

        available_tokens = (
            self.settings.n_ctx
            - self.settings.max_new_tokens
            - self.counter([system_message])
        )
        if available_tokens < 128:
            return {
                "ledger": entries,
                "stop_reason": "error",
                "messages": [
                    AIMessage(
                        "Configured context window is too small for system prompt and response. "
                        "Increase N_CTX or reduce MAX_NEW_TOKENS from config file."
                    )
                ],
            }

        window = trim_messages(
            state["messages"],
            strategy="last",
            start_on="human",
            max_tokens=available_tokens,
            token_counter=self.counter,
        )

        if not window:
            return {
                "ledger": entries,
                "stop_reason": "error",
                "messages": [
                    AIMessage(
                        "Your message does not fit in the configured context window. "
                        "Shorten it or increase N_CTX."
                    )
                ],
            }

        try:
            response = self.model.invoke(
                [
                    system_message,
                    *self._model_view(window, self.settings.tool_result_max_chars),
                ]
            )
        except Exception as exc:
            self._log(
                context,
                state,
                EventType.ERROR,
                {"where": "model", "type": type(exc).__name__, "message": str(exc)},
                llm_cost,
            )
            return {
                "ledger": entries,
                "stop_reason": "error",
                "messages": [
                    AIMessage(
                        "Language model call failed. Check model configuration and application logs."
                    )
                ],
            }

        content = response.content
        raw_text = content if isinstance(content, str) else str(content)
        parsed = parse_tool_calls(raw_text)

        if parsed.calls:
            self._log(
                context,
                state,
                EventType.MODEL_OUTPUT,
                {"content": parsed.raw, "outcome": "tool_calls"},
                llm_cost,
            )
            return {
                "ledger": entries,
                "stop_reason": "tools",
                "messages": [AIMessage(content=parsed.raw, tool_calls=parsed.calls)],
            }

        if parsed.errors:
            self._log(
                context,
                state,
                EventType.MODEL_OUTPUT,
                {"content": parsed.raw, "outcome": "format_error"},
                llm_cost,
            )
            return {
                "ledger": entries,
                "stop_reason": "retry",
                "messages": [
                    AIMessage(content=parsed.raw),
                    HumanMessage(
                        "<tool_response>\nTool-call format error: "
                        + "; ".join(parsed.errors)
                        + ". Use the documented <function> format.\n</tool_response>"
                    ),
                ],
            }

        self._log(
            context,
            state,
            EventType.MODEL_OUTPUT,
            {"content": raw_text, "outcome": "answer"},
            llm_cost,
        )
        return {
            "ledger": entries,
            "stop_reason": "answered",
            "messages": [AIMessage(parsed.text or "I could not produce a response.")],
        }

    @staticmethod
    def _model_view(messages: list, max_tool_chars: int) -> list:
        """Truncate tool output sent to the model (the checkpoint keeps the full text)."""
        visible = []
        for message in messages:
            if isinstance(message, ToolMessage):
                body = str(message.content)
                if len(body) > max_tool_chars:
                    body = (
                        body[:max_tool_chars]
                        + f"... [truncated; original length {len(body)}]"
                    )
                visible.append(
                    HumanMessage(
                        f'<tool_response name="{message.name}">\n{body}\n</tool_response>'
                    )
                )
            elif isinstance(message, AIMessage) and message.tool_calls:
                visible.append(AIMessage(content=str(message.content)))
            else:
                visible.append(message)
        return visible

    # ================================ GATE ================================ #
    def gate_node(self, state: AgentState, runtime: Runtime[Context]) -> dict:
        """Validate batch budget, pause via interrupt() for confirm=True tools, charge approved."""
        context = runtime.context
        calls = state["messages"][-1].tool_calls

        # The whole batch must fit the budget before we ask the user anything.
        try:
            self._charge_actions(state, context, self._planned_tool_costs(calls))
        except BudgetExceeded as exc:
            return self._stop_for_budget(context, state, exc, calls)

        # Keep everything before interrupts free of side effects (LangGraph replays
        # this node from the top on resume).
        approved, declined = [], []
        for call in calls:
            tool = self._by_name.get(call["name"])
            meta = (tool.metadata or {}) if tool is not None else {}
            if meta.get("confirm", False):
                allowed = interrupt(
                    {
                        "tool": call["name"],
                        "args": call["args"],
                        "kind": meta.get("kind", ActionType.WRITE.value),
                        "cost": meta.get("cost", 0),
                    }
                )
                if not allowed:
                    declined.append(call)
                    continue
            approved.append(call)

        # Declined calls cost nothing. Approved ones are charged and logged.
        entries = self._charge_actions(
            state, context, self._planned_tool_costs(approved)
        )
        for call in approved:
            tool = self._by_name.get(call["name"])
            meta = (tool.metadata or {}) if tool is not None else {}
            self._log(
                context,
                state,
                EventType.TOOL_CALL,
                {"name": call["name"], "args": call["args"]},
                meta.get("cost", 0),
            )

        cancelled = [
            ToolMessage(
                json.dumps(
                    {
                        "status": "cancelled",
                        "message": "User declined this operation. Do not retry it.",
                    }
                ),
                tool_call_id=call["id"],
                name=call["name"],
            )
            for call in declined
        ]
        return {
            "ledger": entries,
            "approved": approved,
            "stop_reason": "tools",
            "messages": cancelled,
        }

    def tool_node(self) -> ToolNode:
        return ToolNode(self.tools, handle_tool_errors=True)

    # ================================ INTERNALS ================================ #
    def _charge_actions(self, state: AgentState, context: Context, actions: list):
        return charge(
            state.get("ledger", []),
            context.policy,
            state["turn_id"],
            context.session_id,
            actions,
        )

    def _planned_tool_costs(self, calls: list) -> list[tuple[str, int, str]]:
        planned = []
        for call in calls:
            tool = self._by_name.get(call["name"])
            if tool is not None:
                meta = tool.metadata or {}
                planned.append(
                    (
                        f"tool:{call['name']}",
                        meta.get("cost", 0),
                        meta.get("kind", ActionType.READ.value),
                    )
                )
        return planned

    def _log(self, context: Context, state: AgentState, event_type, payload, cost: int = 0) -> None:
        self.memory.log_event(
            context.session_id, state["turn_id"], event_type, payload, cost
        )

    def _log_new_tool_results(self, context: Context, state: AgentState) -> None:
        """Tool messages after the last AI message are new: write them to the audit log."""
        new_results = []
        for message in reversed(state["messages"]):
            if not isinstance(message, ToolMessage):
                break
            new_results.append(message)
        for message in reversed(new_results):
            self._log(
                context,
                state,
                EventType.TOOL_RESULT,
                {"name": message.name, "content": str(message.content)},
            )

    def _stop_for_budget(
        self, context: Context, state: AgentState, exc: BudgetExceeded, skipped=()
    ) -> dict:
        message = self._budget_message(
            exc, tools_used(state.get("ledger", []), state["turn_id"])
        )
        skipped_messages = [
            ToolMessage(
                json.dumps({"status": "skipped", "reason": "action budget"}),
                tool_call_id=call["id"],
                name=call["name"],
            )
            for call in skipped
        ]
        return {
            "messages": [*skipped_messages, AIMessage(message)],
            "stop_reason": "budget",
        }

    @staticmethod
    def _budget_message(exc: BudgetExceeded, completed: list[str]) -> str:
        suffix = f" Completed tool calls: {', '.join(completed)}." if completed else ""
        return f"Action budget reached: {exc}.{suffix} Submit another request to continue."