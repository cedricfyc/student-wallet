"""OpenAI-specific LangGraph nodes using native tool calling."""

from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    trim_messages,
)
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from StudentWallet.agent.nodes import (
    EXPENSE_CATEGORY_TOOLS,
    AgentNodes,
    EventCallback,
)
from StudentWallet.agent.openai_agent.openai_llm import OpenAIChatModel, _content_to_text
from StudentWallet.agent.prompts import date_context
from StudentWallet.agent.state import AgentState
from StudentWallet.agent.untrusted_text import hide_instructions
from StudentWallet.common.config import Context, Settings
from StudentWallet.common.enum import (
    ActionType,
    EventType,
    validate_expense_category,
)
from StudentWallet.expansions.budget import BudgetExceeded, check_tokens, usage
from StudentWallet.expansions.memory import PostgresLongTermMemory
from StudentWallet.agent.openai_agent.openai_prompts import build_openai_system_prompt


class OpenAIAgentNodes(AgentNodes):
    """Separate OpenAI execution path reusing AgentNodes budget/audit helpers."""

    def __init__(
        self,
        memory: PostgresLongTermMemory,
        settings: Settings,
        tools: list,
        model: OpenAIChatModel,
        on_event: Optional[EventCallback] = None,
    ) -> None:
        super().__init__(
            memory=memory,
            settings=settings,
            tools=tools,
            model=model,
            on_event=on_event,
        )
        self.openai_model: OpenAIChatModel = model


        # Tools are bound to model: works on OpenAI format tool calls
        # XML format tool calls by Qwen, etc. need
        # custom implementation in xml_parser.py
        self.bound_model = model.bind_tools(self.tools)
        self.counter = model.make_token_counter()
        # Tool definitions are sent with every request and count as prompt tokens.
        self.tool_schema_tokens = self.counter(
            [SystemMessage(json.dumps([convert_to_openai_tool(t) for t in self.tools]))]
        )
        self.system_prompt = build_openai_system_prompt(settings)

    # ================================ CALL MODEL ================================ #
    def call_model_node(self, state: AgentState, runtime: Runtime[Context]) -> dict:
        """Inspect tool errors, charge budget, trim context, invoke OpenAI native tools."""
        context = runtime.context

        new_tool_messages = self._trailing_tool_messages(state)
        tool_errors = [
            {"tool": msg.name or "unknown", "error": str(msg.content)}
            for msg in new_tool_messages
            if self._is_tool_execution_error(msg)
        ]

        user_feedback = ""
        if tool_errors:
            decision = interrupt(
                {
                    "type": "tool_error",
                    "tool": ", ".join(err["tool"] for err in tool_errors),
                    "errors": tool_errors,
                }
            )
            if isinstance(decision, dict):
                user_feedback = str(decision.get("feedback", "")).strip()
            elif isinstance(decision, str):
                user_feedback = decision.strip()

        self._log_tool_results(context, state, new_tool_messages)

        prefix_msgs: list[BaseMessage] = (
            [HumanMessage(f"User feedback on tool error:\n{user_feedback}")]
            if user_feedback
            else []
        )

        llm_cost = context.policy.llm_call_cost
        try:
            entries = self._charge_actions(
                state, context, [("llm_call", llm_cost, ActionType.LLM)]
            )
        except BudgetExceeded as error:
            self._emit("budget_exceeded", {"scope": error.scope, "message": str(error)})
            return self._stop_for_budget(context, state, error)

        facts = self._get_facts(state["turn_id"], context.student_id)
        memory_text = "\n\nRemembered facts:\n- " + "\n- ".join(facts) if facts else ""
        today = date_context(datetime.now(ZoneInfo(self.settings.timezone)), self.settings.timezone)
        system_message = SystemMessage(
            f"{self.system_prompt}\n\n{today}"
            + memory_text
        )

        max_ctx = self.openai_model.openai_settings.max_context_tokens
        max_out = self.openai_model.openai_settings.max_tokens
        available_tokens = max_ctx - max_out - self.counter([system_message])
        if available_tokens < 128:
            return {
                "ledger": entries,
                "stop_reason": "error",
                "messages": [
                    *prefix_msgs,
                    AIMessage(
                        "OPENAI_MAX_CONTEXT_TOKENS is too small for system prompt and response."
                    ),
                ],
            }

        history_messages = [*state["messages"], *prefix_msgs]
        window = trim_messages(
            history_messages,
            strategy="last",
            start_on="human",
            max_tokens=available_tokens,
            token_counter=self.counter,
        )
        window = self._drop_leading_orphan_tool_messages(window)

        if not window:
            return {
                "ledger": entries,
                "stop_reason": "error",
                "messages": [
                    *prefix_msgs,
                    AIMessage(
                        "Your message does not fit in OPENAI_MAX_CONTEXT_TOKENS."
                    ),
                ],
            }

        prompt = [
            system_message,
            *self._model_view(window, self.settings.tool_result_max_chars),
        ]
        prompt_tokens = self.counter(prompt) + self.tool_schema_tokens
        try:
            check_tokens(
                state.get("ledger", []),
                context.policy,
                state["turn_id"],
                context.session_id,
                prompt_tokens + max_out,
            )
        except BudgetExceeded as error:
            self._emit("budget_exceeded", {"scope": error.scope, "message": str(error)})
            return self._stop_for_budget(context, state, error)

        step_num = (
            usage(state.get("ledger", []), state["turn_id"], context.session_id)["steps"]
            + 1
        )
        t0 = time.perf_counter()
        try:
            response = self.bound_model.invoke(prompt)
        except Exception as exc:
            entries[0]["tokens"] = prompt_tokens
            elapsed_s = time.perf_counter() - t0
            self._emit(
                "model_error",
                {"step": step_num, "elapsed_s": elapsed_s, "error": str(exc)},
            )
            self._log(
                context,
                state,
                EventType.ERROR,
                {"where": "openai_model", "type": type(exc).__name__, "message": str(exc)},
                llm_cost,
            )
            return {
                "ledger": entries,
                "stop_reason": "error",
                "messages": [
                    *prefix_msgs,
                    AIMessage(
                        "OpenAI model call failed. Check openai_api.env and application logs."
                    ),
                ],
            }

        elapsed_s = time.perf_counter() - t0
        tokens = self._token_usage(response, prompt_tokens)
        entries[0]["tokens"] = tokens["input"] + tokens["output"]
        tool_calls = list(getattr(response, "tool_calls", None) or [])
        text = _content_to_text(response.content).strip()

        if tool_calls:
            self._emit(
                "model_call",
                {
                    "step": step_num,
                    "elapsed_s": elapsed_s,
                    "outcome": "tool_calls",
                    "tools": [c["name"] for c in tool_calls],
                },
            )
            self._log(
                context,
                state,
                EventType.MODEL_OUTPUT,
                {
                    "content": text,
                    "tool_calls": [c["name"] for c in tool_calls],
                    "outcome": "tool_calls",
                    "elapsed_s": round(elapsed_s, 3),
                    "tokens": tokens,
                },
                llm_cost,
            )
            return {
                "ledger": entries,
                "stop_reason": "tools",
                "messages": [*prefix_msgs, response],
            }

        self._emit(
            "model_call",
            {"step": step_num, "elapsed_s": elapsed_s, "outcome": "answer"},
        )
        self._log(
            context,
            state,
            EventType.MODEL_OUTPUT,
            {"content": text, "outcome": "answer", "elapsed_s": round(elapsed_s, 3), "tokens": tokens},
            llm_cost,
        )
        return {
            "ledger": entries,
            "stop_reason": "answered",
            "messages": [
                *prefix_msgs,
                AIMessage(content=text or "I could not produce a response."),
            ],
        }

    # ================================ GATE ================================ #
    def gate_node(self, state: AgentState, runtime: Runtime[Context]) -> dict:
        """Validate, budget-check, confirm, and return ToolMessage for every non-approved call."""
        context = runtime.context
        calls = state["messages"][-1].tool_calls

        valid_calls: list[dict] = []
        validation_failures: list[tuple[dict, str]] = []
        for call in calls:
            tool = self._by_name.get(call["name"])
            if tool is None:
                validation_failures.append(
                    (call, f"Unknown tool {call['name']!r}. Call only bound tools.")
                )
                continue

            if call["name"] in EXPENSE_CATEGORY_TOOLS and "category" in call.get("args", {}):
                try:
                    validate_expense_category(str(call["args"]["category"]))
                except ValueError as exc:
                    validation_failures.append((call, str(exc)))
                    continue

            valid_calls.append(call)

        try:
            self._charge_actions(
                state,
                context,
                self._planned_tool_costs(valid_calls, context.policy),
            )
        except BudgetExceeded as exc:
            self._emit("budget_exceeded", {"scope": exc.scope, "message": str(exc)})
            return self._stop_for_budget(context, state, exc, calls)

        approved: list[dict] = []
        declined: list[dict] = []
        revisions: list[tuple[dict, str]] = []

        for call in valid_calls:
            tool = self._by_name[call["name"]]
            meta = tool.metadata or {}
            if meta.get("confirm", False):
                decision = interrupt(
                    {
                        "type": "confirm_tool",
                        "tool": call["name"],
                        "args": call["args"],
                        "kind": meta.get("kind", ActionType.WRITE.value),
                        "cost": self._resolve_tool_cost(context.policy, meta),
                    }
                )
                if isinstance(decision, dict):
                    allowed = bool(decision.get("approved", False))
                    feedback = str(decision.get("feedback", "")).strip()
                else:
                    allowed, feedback = bool(decision), ""

                if not allowed:
                    if feedback:
                        revisions.append((call, feedback))
                    else:
                        declined.append(call)
                    continue
            approved.append(call)

        entries = self._charge_actions(
            state,
            context,
            self._planned_tool_costs(approved, context.policy),
        )
        for call in approved:
            tool = self._by_name[call["name"]]
            meta = tool.metadata or {}
            cost = self._resolve_tool_cost(context.policy, meta)
            self._emit("tool_call", {"name": call["name"], "args": call["args"], "cost": cost})
            self._log(
                context,
                state,
                EventType.TOOL_CALL,
                {"name": call["name"], "args": call["args"]},
                cost,
            )

        for call, reason in validation_failures:
            self._emit(
                "validation_error",
                {"name": call["name"], "args": call.get("args", {}), "error": reason},
            )

        # OpenAI requires exactly one ToolMessage for EVERY tool_call_id, including declined calls.
        feedback_messages = (
            [
                ToolMessage(
                    json.dumps(
                        {
                            "status": "validation_error",
                            "error": reason,
                            "message": "Invalid tool arguments. Fix error and retry.",
                        }
                    ),
                    tool_call_id=call["id"],
                    name=call["name"],
                )
                for call, reason in validation_failures
            ]
            + [
                ToolMessage(
                    json.dumps(
                        {
                            "status": "needs_revision",
                            "rejected_args": call["args"],
                            "user_feedback": fb,
                            "message": (
                                "User rejected this tool call with feedback. "
                                "Update arguments per user_feedback and call the tool again."
                            ),
                        }
                    ),
                    tool_call_id=call["id"],
                    name=call["name"],
                )
                for call, fb in revisions
            ]
            + [
                ToolMessage(
                    json.dumps(
                        {
                            "status": "cancelled",
                            "message": "User cancelled this tool call. Accept politely and do not retry.",
                        }
                    ),
                    tool_call_id=call["id"],
                    name=call["name"],
                )
                for call in declined
            ]
        )

        return {
            "ledger": entries,
            "approved": approved,
            "stop_reason": "tools",
            "messages": feedback_messages,
        }

    # ================================ INTERNALS ================================ #
    @staticmethod
    def _model_view(messages: list[BaseMessage], max_tool_chars: int) -> list[BaseMessage]:
        """Preserve native AIMessage.tool_calls and ToolMessage.tool_call_id; truncate long bodies."""
        visible: list[BaseMessage] = []
        for message in messages:
            if isinstance(message, ToolMessage):
                body = hide_instructions(str(message.content))
                if len(body) > max_tool_chars:
                    body = (
                        body[:max_tool_chars]
                        + f"... [truncated; original length {len(body)}]"
                    )
                visible.append(
                    ToolMessage(
                        content=body,
                        tool_call_id=message.tool_call_id,
                        name=message.name,
                    )
                )
            else:
                visible.append(message)
        return visible

    @staticmethod
    def _drop_leading_orphan_tool_messages(
        messages: list[BaseMessage],
    ) -> list[BaseMessage]:
        idx = 0
        while idx < len(messages) and isinstance(messages[idx], ToolMessage):
            idx += 1
        return messages[idx:]