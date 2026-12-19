"""LangGraph node implementations: ``call_model``, ``gate``, and ``tools``."""

from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    trim_messages,
)
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from StudentWallet.agent.llm import LlamaCppChatModel, make_token_counter
from StudentWallet.agent.prompts import build_system_prompt, date_context
from StudentWallet.agent.state import AgentState
from StudentWallet.agent.untrusted_text import hide_instructions
from StudentWallet.common.config import Context, Settings
from StudentWallet.common.enum import (
    ActionType,
    EventType,
    validate_expense_category,
)
from StudentWallet.expansions.budget import (
    BudgetExceeded,
    BudgetPolicy,
    charge,
    check_tokens,
    tools_used,
    usage,
)
from StudentWallet.expansions.memory import PostgresLongTermMemory
from StudentWallet.tools.agent_tool import render_compact
from StudentWallet.tools.xml_parser import parse_tool_calls

EventCallback = Callable[[str, dict[str, Any]], None]

# Tools whose `category` arg must match EXPENSE_CATEGORIES before user prompt.
EXPENSE_CATEGORY_TOOLS: frozenset[str] = frozenset(
    {"add_expense", "add_recurring_expense"}
)


class AgentNodes:
    """Encapsulates the three graph nodes and their shared dependencies."""

    def __init__(
        self,
        memory: PostgresLongTermMemory,
        settings: Settings,
        tools: list,
        model=None,
        on_event: Optional[EventCallback] = None,
    ) -> None:
        if model is None:
            model = LlamaCppChatModel(settings=settings).load_chat_model()
        self.model = model
        self.counter = make_token_counter(self.model)
        self.tool_schema_tokens = 0  # local prompts already contain the tool list
        self.memory = memory
        self.settings = settings
        self.tools = list(tools)
        self._by_name = {tool.name: tool for tool in self.tools}
        self.on_event = on_event

        # Cache student facts per (turn_id, student_id) to avoid repeat DB hits in loops.
        self._facts_cache: Optional[tuple[str, str, list[str]]] = None

        policy = BudgetPolicy.from_settings(settings)
        try:
            tools_text = render_compact(self.tools, policy=policy)
        except TypeError:
            tools_text = render_compact(self.tools)
        self.system_prompt = build_system_prompt(tools_text, settings)

    # ================================ CALL MODEL ================================ #
    def call_model_node(self, state: AgentState, runtime: Runtime[Context]) -> dict:
        """Inspect tool errors, charge LLM budget, trim context, invoke model, parse XML."""
        context = runtime.context

        # 1. Read-only check BEFORE side effects so LangGraph interrupt replay stays safe.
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

        # 2. Audit-log and trace new tool outputs once (after any interrupt).
        self._log_tool_results(context, state, new_tool_messages)

        feedback_msg = (
            HumanMessage(f"<user_feedback>\n{user_feedback}\n</user_feedback>")
            if user_feedback
            else None
        )
        prefix_msgs: list[BaseMessage] = [feedback_msg] if feedback_msg else []

        # 3. Enforce LLM step & credit budget.
        llm_cost = context.policy.llm_call_cost
        try:
            entries = self._charge_actions(
                state, context, [("llm_call", llm_cost, ActionType.LLM)]
            )
        except BudgetExceeded as error:
            self._emit("budget_exceeded", {"scope": error.scope, "message": str(error)})
            return self._stop_for_budget(context, state, error)

        # 4. Build system message with cached facts + fresh date.
        facts = self._get_facts(state["turn_id"], context.student_id)
        memory_text = "\n\nRemembered facts:\n- " + "\n- ".join(facts) if facts else ""

        today = date_context(datetime.now(ZoneInfo(self.settings.timezone)), self.settings.timezone)
        system_message = SystemMessage(
            f"{self.system_prompt}\n\n{today}"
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
                    *prefix_msgs,
                    AIMessage(
                        "Configured context window is too small for system prompt and response. "
                        "Increase N_CTX or reduce MAX_NEW_TOKENS from config file."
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

        if not window:
            return {
                "ledger": entries,
                "stop_reason": "error",
                "messages": [
                    *prefix_msgs,
                    AIMessage(
                        "Your message does not fit in the configured context window. "
                        "Shorten it or increase N_CTX."
                    ),
                ],
            }

        # 5. Enforce token limits, then invoke model and measure latency.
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
                prompt_tokens + self.settings.max_new_tokens,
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
            response = self.model.invoke(prompt)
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
                {"where": "model", "type": type(exc).__name__, "message": str(exc)},
                llm_cost,
            )
            return {
                "ledger": entries,
                "stop_reason": "error",
                "messages": [
                    *prefix_msgs,
                    AIMessage(
                        "Language model call failed. Check model configuration and application logs."
                    ),
                ],
            }

        elapsed_s = time.perf_counter() - t0
        tokens = self._token_usage(response, prompt_tokens)
        entries[0]["tokens"] = tokens["input"] + tokens["output"]
        content = response.content
        raw_text = content if isinstance(content, str) else str(content)
        parsed = parse_tool_calls(raw_text)

        if parsed.calls:
            self._emit(
                "model_call",
                {
                    "step": step_num,
                    "elapsed_s": elapsed_s,
                    "outcome": "tool_calls",
                    "tools": [c["name"] for c in parsed.calls],
                },
            )
            self._log(
                context,
                state,
                EventType.MODEL_OUTPUT,
                {"content": parsed.raw, "outcome": "tool_calls", "elapsed_s": round(elapsed_s, 3), "tokens": tokens},
                llm_cost,
            )
            return {
                "ledger": entries,
                "stop_reason": "tools",
                "messages": [
                    *prefix_msgs,
                    AIMessage(content=parsed.raw, tool_calls=parsed.calls),
                ],
            }

        if parsed.errors:
            self._emit(
                "xml_error",
                {
                    "step": step_num,
                    "elapsed_s": elapsed_s,
                    "errors": parsed.errors,
                    "raw": parsed.raw,
                },
            )
            self._log(
                context,
                state,
                EventType.MODEL_OUTPUT,
                {
                    "content": parsed.raw,
                    "outcome": "format_error",
                    "errors": parsed.errors,
                    "elapsed_s": round(elapsed_s, 3),
                    "tokens": tokens,
                },
                llm_cost,
            )
            return {
                "ledger": entries,
                "stop_reason": "retry",
                "messages": [
                    *prefix_msgs,
                    AIMessage(content=parsed.raw),
                    HumanMessage(
                        "<tool_response>\nTool-call format error: "
                        + "; ".join(parsed.errors)
                        + ". Use the documented <function> format.\n</tool_response>"
                    ),
                ],
            }

        self._emit(
            "model_call",
            {"step": step_num, "elapsed_s": elapsed_s, "outcome": "answer"},
        )
        self._log(
            context,
            state,
            EventType.MODEL_OUTPUT,
            {"content": raw_text, "outcome": "answer", "elapsed_s": round(elapsed_s, 3), "tokens": tokens},
            llm_cost,
        )
        return {
            "ledger": entries,
            "stop_reason": "answered",
            "messages": [
                *prefix_msgs,
                AIMessage(parsed.text or "I could not produce a response."),
            ],
        }

    @staticmethod
    def _model_view(messages: list, max_tool_chars: int) -> list:
        """Truncate tool output sent to the model (state keeps full text)."""
        visible = []
        for message in messages:
            if isinstance(message, ToolMessage):
                body = hide_instructions(str(message.content))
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
        """Validate tool names/categories, check budget, prompt confirm=True, charge approved."""
        context = runtime.context
        calls = state["messages"][-1].tool_calls

        # 1. Validate tool existence & hardcoded expense categories BEFORE interrupts.
        valid_calls: list[dict] = []
        validation_failures: list[tuple[dict, str]] = []
        for call in calls:
            tool = self._by_name.get(call["name"])
            if tool is None:
                validation_failures.append(
                    (
                        call,
                        f"Unknown tool {call['name']!r}. Use only tools listed in AVAILABLE TOOLS.",
                    )
                )
                continue

            if call["name"] in EXPENSE_CATEGORY_TOOLS and "category" in call.get("args", {}):
                try:
                    validate_expense_category(str(call["args"]["category"]))
                except ValueError as exc:
                    validation_failures.append((call, str(exc)))
                    continue

            valid_calls.append(call)

        # 2. Whole valid batch must fit budget before asking user anything.
        try:
            self._charge_actions(
                state,
                context,
                self._planned_tool_costs(valid_calls, context.policy),
            )
        except BudgetExceeded as exc:
            self._emit("budget_exceeded", {"scope": exc.scope, "message": str(exc)})
            return self._stop_for_budget(context, state, exc, calls)

        # 3. Keep everything before/during interrupts side-effect-free (replayed on resume).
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

        # 4. Side effects only after all interrupts resolve.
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

        feedback_messages = (
                [
                ToolMessage(
                    json.dumps(
                        {
                            "status": "validation_error",
                            "error": reason,
                            "message": "Invalid tool call arguments. Fix error and retry.",
                        }
                    ),
                    tool_call_id=call["id"],
                    name=call["name"],
                )
                for call, reason in validation_failures
            ]
            # Tool call needs revision after rejection by user
            + [
                ToolMessage(
                    json.dumps(
                        {
                            "status": "needs_revision",
                            "rejected_args": call["args"],
                            "user_feedback": fb,
                            "message": (
                                "User rejected this tool call and gave feedback. "
                                "Modify the arguments according to user_feedback and emit the updated <function> call."
                            ),
                        }
                    ),
                    tool_call_id=call["id"],
                    name=call["name"],
                )
                for call, fb in revisions
            ]
            # Tell the model about a plain "no", otherwise it would ask again.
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

    def tool_node(self) -> ToolNode:
        return ToolNode(self.tools, handle_tool_errors=True)

    # ================================ INTERNALS ================================ #
    def _emit(self, event_kind: str, data: dict[str, Any]) -> None:
        if self.on_event is not None:
            self.on_event(event_kind, data)

    def _get_facts(self, turn_id: str, student_id: str) -> list[str]:
        if (
            self._facts_cache is not None
            and self._facts_cache[0] == turn_id
            and self._facts_cache[1] == student_id
        ):
            return self._facts_cache[2]
        facts = self.memory.facts(student_id)
        self._facts_cache = (turn_id, student_id, facts)
        return facts

    @staticmethod
    def _resolve_tool_cost(policy: BudgetPolicy, meta: dict[str, Any]) -> int:
        kind = meta.get("kind", ActionType.READ.value)
        override = meta.get("cost")
        if hasattr(policy, "tool_cost"):
            return policy.tool_cost(kind, override)
        return 0 if override is None else int(override)

    def _token_usage(self, response: Any, prompt_tokens: int) -> dict[str, int]:
        """Tokens reported by the model, or an estimate when it reports none."""
        meta = getattr(response, "usage_metadata", None)
        if meta:
            return {"input": int(meta["input_tokens"]), "output": int(meta["output_tokens"])}
        return {"input": prompt_tokens, "output": self.counter([response])}

    def _charge_actions(self, state: AgentState, context: Context, actions: list):
        return charge(
            state.get("ledger", []),
            context.policy,
            state["turn_id"],
            context.session_id,
            actions,
        )

    def _planned_tool_costs(
        self, calls: list, policy: BudgetPolicy
    ) -> list[tuple[str, int, str]]:
        planned = []
        for call in calls:
            tool = self._by_name.get(call["name"])
            if tool is not None:
                meta = tool.metadata or {}
                planned.append(
                    (
                        f"tool:{call['name']}",
                        self._resolve_tool_cost(policy, meta),
                        meta.get("kind", ActionType.READ.value),
                    )
                )
        return planned

    def _log(
        self,
        context: Context,
        state: AgentState,
        event_type: EventType,
        payload: dict[str, Any],
        cost: int = 0,
    ) -> None:
        self.memory.log_event(
            context.session_id, state["turn_id"], event_type, payload, cost
        )

    @staticmethod
    def _trailing_tool_messages(state: AgentState) -> list[ToolMessage]:
        """Collect contiguous ToolMessages after the last non-ToolMessage."""
        results: list[ToolMessage] = []
        for message in reversed(state["messages"]):
            if not isinstance(message, ToolMessage):
                break
            results.append(message)
        results.reverse()
        return results

    @staticmethod
    def _is_tool_execution_error(message: ToolMessage) -> bool:
        """True for ToolNode runtime exceptions; False for gate_node JSON responses."""
        if getattr(message, "status", None) == "error":
            return True
        return str(message.content).startswith("Error:")

    def _log_tool_results(
        self,
        context: Context,
        state: AgentState,
        messages: list[ToolMessage],
    ) -> None:
        for message in messages:
            content_str = str(message.content)
            is_error = self._is_tool_execution_error(message)
            self._emit(
                "tool_result",
                {"name": message.name, "content": content_str, "is_error": is_error},
            )
            self._log(
                context,
                state,
                EventType.TOOL_RESULT,
                {"name": message.name, "content": content_str, "is_error": is_error},
            )

    def _stop_for_budget(
        self,
        context: Context,
        state: AgentState,
        exc: BudgetExceeded,
        skipped=(),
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