"""LangGraph workflow: model -> approval/budget gate -> tools -> model.

The graph contains no finance-domain SQL. Future finance tools should own
transaction validation and database access; this graph governs safe execution.
"""
from __future__ import annotations

import json
import operator
from typing import Annotated

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage, trim_messages
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime
from langgraph.types import Send, interrupt

from studentwallet.budget import BudgetExceeded, charge, tools_used
from studentwallet.config import Context, Settings
from studentwallet.llm import make_token_counter
from studentwallet.prompts import build_system_prompt
from studentwallet.tools.registry import render_compact
from studentwallet.xml_parser import parse_tool_calls


class AgentState(MessagesState):
    """State persisted per conversation thread."""

    turn_id: str
    stop_reason: str
    approved: list[dict]
    ledger: Annotated[list[dict], operator.add]


def _budget_message(exc: BudgetExceeded, completed: list[str]) -> str:
    suffix = f" Completed tool calls: {', '.join(completed)}." if completed else ""
    return f"Action budget reached: {exc}.{suffix} Submit another request to continue."


def _model_view(messages, max_tool_chars: int):
    """Truncate tool output sent back to model, while checkpoint retains full output."""
    visible = []
    for message in messages:
        if isinstance(message, ToolMessage):
            body = str(message.content)
            if len(body) > max_tool_chars:
                body = body[:max_tool_chars] + f"... [truncated; original length {len(body)}]"
            visible.append(HumanMessage(
                f'<tool_response name="{message.name}">\n{body}\n</tool_response>'
            ))
        else:
            visible.append(message)
    return visible


def build_graph(model, tools: list, settings: Settings, *, checkpointer, store):
    """Compile agent workflow using injected model, tools, saver, and store."""
    counter = make_token_counter(model)
    by_name = {tool.name: tool for tool in tools}
    prompt = build_system_prompt(render_compact(tools), settings)
    tool_node = ToolNode(tools, handle_tool_errors=True)

    def charge_actions(state, context: Context, actions):
        return charge(
            state.get("ledger", []), context.policy,
            state["turn_id"], context.session_id, actions,
        )

    def planned_tool_costs(calls):
        planned = []
        for call in calls:
            tool = by_name.get(call["name"])
            # Unknown tool names are left to ToolNode's normal error handling.
            if tool is not None:
                metadata = tool.metadata
                planned.append((
                    f"tool:{call['name']}",
                    metadata["cost"],
                    metadata["kind"],
                ))
        return planned

    def stop_for_budget(state, exc, skipped=()):
        message = _budget_message(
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

    def call_model(state: AgentState, runtime: Runtime[Context]):
        context = runtime.context
        settings = context.settings
        try:
            new_entries = charge_actions(
                state, context,
                [("llm_call", context.policy.llm_call_cost, "llm")],
            )
        except BudgetExceeded as exc:
            return stop_for_budget(state, exc)

        # Long-term memory is contextual information, never an accounting ledger.
        memories = runtime.store.search(
            ("student", str(settings.student_id), "facts"), limit=10
        )
        facts = [item.value.get("fact", "") for item in memories if item.value.get("fact")]
        memory_text = (
            "\n\nRemembered preferences/facts:\n- " + "\n- ".join(facts)
            if facts else ""
        )
        system_message = SystemMessage(prompt + memory_text)

        available_tokens = settings.n_ctx - settings.max_new_tokens - counter([system_message])
        if available_tokens < 128:
            return {
                "ledger": new_entries,
                "stop_reason": "error",
                "messages": [AIMessage(
                    "Configured context window is too small for system prompt and response. "
                    "Increase N_CTX or reduce MAX_NEW_TOKENS."
                )],
            }

        window = trim_messages(
            state["messages"],
            strategy="last",
            start_on="human",
            max_tokens=available_tokens,
            token_counter=counter,
        )
        try:
            response = model.invoke([
                system_message,
                *_model_view(window, settings.tool_result_max_chars),
            ])
        except Exception:
            # Avoid returning local paths, credentials, or raw provider exceptions.
            return {
                "ledger": new_entries,
                "stop_reason": "error",
                "messages": [AIMessage(
                    "Language model call failed. Check model configuration and application logs."
                )],
            }

        raw_content = response.content
        raw_text = raw_content if isinstance(raw_content, str) else str(raw_content)
        parsed = parse_tool_calls(raw_text)

        if parsed.calls:
            return {
                "ledger": new_entries,
                "stop_reason": "tools",
                "messages": [AIMessage(content=parsed.raw, tool_calls=parsed.calls)],
            }
        if parsed.errors:
            return {
                "ledger": new_entries,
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
        return {
            "ledger": new_entries,
            "stop_reason": "answered",
            "messages": [AIMessage(parsed.text or "I could not produce a response.")],
        }

    def gate(state: AgentState, runtime: Runtime[Context]):
        context = runtime.context
        calls = state["messages"][-1].tool_calls

        # Validate total planned cost before asking for approvals. No ledger write yet.
        try:
            charge_actions(state, context, planned_tool_costs(calls))
        except BudgetExceeded as exc:
            return stop_for_budget(state, exc, calls)

        approved, declined = [], []
        for call in calls:
            tool = by_name.get(call["name"])
            metadata = tool.metadata if tool is not None else None
            if metadata and metadata.get("confirm", False):
                allowed = interrupt({
                    "tool": call["name"],
                    "args": call["args"],
                    "kind": metadata["kind"],
                    "cost": metadata["cost"],
                })
                if not allowed:
                    declined.append(call)
                    continue
            approved.append(call)

        # Charge only actions that will execute. Declined calls cost no credits.
        entries = charge_actions(state, context, planned_tool_costs(approved))
        cancelled = [
            ToolMessage(
                json.dumps({
                    "status": "cancelled",
                    "message": "User declined this operation. Do not retry it.",
                }),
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

    def after_model(state: AgentState):
        return {"tools": "gate", "retry": "call_model"}.get(state["stop_reason"], END)

    def after_gate(state: AgentState):
        if state["stop_reason"] != "tools":
            return END
        if not state["approved"]:
            return "call_model"
        # One Send per approved call; LangGraph can execute independent tools in parallel.
        return [
            Send("tools", {
                "messages": [AIMessage(content="", tool_calls=[call])]
            })
            for call in state["approved"]
        ]

    workflow = StateGraph(AgentState, context_schema=Context)
    workflow.add_node("call_model", call_model)
    workflow.add_node("gate", gate)
    workflow.add_node("tools", tool_node)
    workflow.add_edge(START, "call_model")
    workflow.add_conditional_edges("call_model", after_model, ["gate", "call_model", END])
    workflow.add_conditional_edges("gate", after_gate, ["tools", "call_model", END])
    workflow.add_edge("tools", "call_model")
    return workflow.compile(checkpointer=checkpointer, store=store)
