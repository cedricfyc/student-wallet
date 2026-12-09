"""LangGraph workflow: model -> approval/budget gate -> tools -> model.

  * The CHECKPOINTER stores the conversation (messages + budget ledger).
  * `interrupt()` pauses the graph in `gate` to ask the user to approve risky
    tools; agent.py resumes it with the answer.
  * Our own LongTermMemory (memory.py) receives an audit event for every model
    call, tool call and tool result, and supplies remembered facts.

The graph contains no finance SQL: tools own that.
"""
from __future__ import annotations

import json
import operator
from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage, trim_messages
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime
from langgraph.types import Send, interrupt

from studentwallet.budget import BudgetExceeded, charge, tools_used
from studentwallet.config import Context, Settings
from studentwallet.llm import make_token_counter
from studentwallet.memory import ERROR, MODEL_OUTPUT, TOOL_CALL, TOOL_RESULT, LongTermMemory
from studentwallet.prompts import build_system_prompt
from studentwallet.tools.registry import render_compact
from studentwallet.xml_parser import parse_tool_calls


class AgentState(MessagesState):
    """Saved by the checkpointer for every conversation thread."""

    turn_id: str
    stop_reason: str
    approved: list[dict]
    ledger: Annotated[list[dict], operator.add]


def _budget_message(exc: BudgetExceeded, completed: list[str]) -> str:
    suffix = f" Completed tool calls: {', '.join(completed)}." if completed else ""
    return f"Action budget reached: {exc}.{suffix} Submit another request to continue."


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


def build_graph(model, tools: list, settings: Settings, memory: LongTermMemory, *, checkpointer):
    counter = make_token_counter(model)
    by_name = {tool.name: tool for tool in tools}
    prompt = build_system_prompt(render_compact(tools), settings)
    tool_node = ToolNode(tools, handle_tool_errors=True)

    def charge_actions(state, context: Context, actions):
        return charge(state.get("ledger", []), context.policy,
                      state["turn_id"], context.session_id, actions)

    def planned_tool_costs(calls):
        planned = []
        for call in calls:
            tool = by_name.get(call["name"])
            if tool is not None:   # unknown tool names: ToolNode returns an error message
                planned.append((f"tool:{call['name']}", tool.metadata["cost"], tool.metadata["kind"]))
        return planned

    def log(context: Context, state, event_type, payload, cost=0):
        memory.log_event(context.session_id, state["turn_id"], event_type, payload, cost)

    def log_new_tool_results(context: Context, state):
        """Tool messages after the last AI message are new: write them to the audit log."""
        new = []
        for message in reversed(state["messages"]):
            if not isinstance(message, ToolMessage):
                break
            new.append(message)
        for message in reversed(new):
            log(context, state, TOOL_RESULT, {"name": message.name, "content": str(message.content)})

    def stop_for_budget(context: Context, state, exc, skipped=()):
        message = _budget_message(exc, tools_used(state.get("ledger", []), state["turn_id"]))
        skipped_messages = [
            ToolMessage(json.dumps({"status": "skipped", "reason": "action budget"}),
                        tool_call_id=call["id"], name=call["name"])
            for call in skipped
        ]
        return {"messages": [*skipped_messages, AIMessage(message)], "stop_reason": "budget"}

    # ------------------------------------------------------------ call_model
    def call_model(state: AgentState, runtime: Runtime[Context]):
        context = runtime.context
        log_new_tool_results(context, state)

        llm_cost = context.policy.llm_call_cost
        try:
            entries = charge_actions(state, context, [("llm_call", llm_cost, "llm")])
        except BudgetExceeded as exc:
            return stop_for_budget(context, state, exc)

        # Remembered facts come from our own long-term memory.
        facts = memory.facts(context.student_id)
        memory_text = "\n\nRemembered facts:\n- " + "\n- ".join(facts) if facts else ""
        # Date is computed per call: a resumed thread can live for days.
        today = datetime.now(ZoneInfo(settings.timezone)).strftime("%A %Y-%m-%d")
        system_message = SystemMessage(f"{prompt}\n\nToday is {today} ({settings.timezone})."
                                       + memory_text)

        available = settings.n_ctx - settings.max_new_tokens - counter([system_message])
        if available < 128:
            return {"ledger": entries, "stop_reason": "error", "messages": [AIMessage(
                "Configured context window is too small for system prompt and response. "
                "Increase N_CTX or reduce MAX_NEW_TOKENS.")]}

        window = trim_messages(state["messages"], strategy="last", start_on="human",
                               max_tokens=available, token_counter=counter)
        if not window:
            return {"ledger": entries, "stop_reason": "error", "messages": [AIMessage(
                "Your message does not fit in the configured context window. "
                "Shorten it or increase N_CTX.")]}
        try:
            response = model.invoke([system_message,
                                     *_model_view(window, settings.tool_result_max_chars)])
        except Exception as exc:
            log(context, state, ERROR, {"where": "model", "type": type(exc).__name__,
                                          "message": str(exc)}, llm_cost)
            return {"ledger": entries, "stop_reason": "error", "messages": [AIMessage(
                "Language model call failed. Check model configuration and application logs.")]}

        content = response.content
        raw_text = content if isinstance(content, str) else str(content)
        parsed = parse_tool_calls(raw_text)

        if parsed.calls:
            log(context, state, MODEL_OUTPUT, {"content": parsed.raw, "outcome": "tool_calls"}, llm_cost)
            return {"ledger": entries, "stop_reason": "tools",
                    "messages": [AIMessage(content=parsed.raw, tool_calls=parsed.calls)]}
        if parsed.errors:
            log(context, state, MODEL_OUTPUT, {"content": parsed.raw, "outcome": "format_error"}, llm_cost)
            return {"ledger": entries, "stop_reason": "retry", "messages": [
                AIMessage(content=parsed.raw),
                HumanMessage("<tool_response>\nTool-call format error: " + "; ".join(parsed.errors)
                             + ". Use the documented <function> format.\n</tool_response>"),
            ]}
        log(context, state, MODEL_OUTPUT, {"content": raw_text, "outcome": "answer"}, llm_cost)
        return {"ledger": entries, "stop_reason": "answered",
                "messages": [AIMessage(parsed.text or "I could not produce a response.")]}

    # ------------------------------------------------------------------ gate
    def gate(state: AgentState, runtime: Runtime[Context]):
        context = runtime.context
        calls = state["messages"][-1].tool_calls

        # The whole batch must fit the budget before we ask the user anything.
        try:
            charge_actions(state, context, planned_tool_costs(calls))
        except BudgetExceeded as exc:
            return stop_for_budget(context, state, exc, calls)

        # NOTE: on resume LangGraph re-runs this node from the top; interrupt()
        # then returns the saved answers. So keep everything before the
        # interrupts free of side effects (no logging, no charging).
        approved, declined = [], []
        for call in calls:
            tool = by_name.get(call["name"])
            meta = tool.metadata if tool is not None else None
            if meta and meta.get("confirm", False):
                allowed = interrupt({"tool": call["name"], "args": call["args"],
                                     "kind": meta["kind"], "cost": meta["cost"]})
                if not allowed:
                    declined.append(call)
                    continue
            approved.append(call)

        # Declined calls cost nothing. Approved ones are charged and logged.
        entries = charge_actions(state, context, planned_tool_costs(approved))
        for call in approved:
            tool = by_name.get(call["name"])
            log(context, state, TOOL_CALL, {"name": call["name"], "args": call["args"]},
                tool.metadata["cost"] if tool is not None else 0)

        cancelled = [
            ToolMessage(json.dumps({"status": "cancelled",
                                    "message": "User declined this operation. Do not retry it."}),
                        tool_call_id=call["id"], name=call["name"])
            for call in declined
        ]
        return {"ledger": entries, "approved": approved, "stop_reason": "tools",
                "messages": cancelled}

    # --------------------------------------------------------------- routing
    def after_model(state: AgentState):
        return {"tools": "gate", "retry": "call_model"}.get(state["stop_reason"], END)

    def after_gate(state: AgentState):
        if state["stop_reason"] != "tools":
            return END
        if not state["approved"]:
            return "call_model"
        # One Send per approved call so independent tools can run in parallel.
        return [Send("tools", {"messages": [AIMessage(content="", tool_calls=[call])]})
                for call in state["approved"]]

    workflow = StateGraph(AgentState, context_schema=Context)
    workflow.add_node("call_model", call_model)
    workflow.add_node("gate", gate)
    workflow.add_node("tools", tool_node)
    workflow.add_edge(START, "call_model")
    workflow.add_conditional_edges("call_model", after_model, ["gate", "call_model", END])
    workflow.add_conditional_edges("gate", after_gate, ["tools", "call_model", END])
    workflow.add_edge("tools", "call_model")
    return workflow.compile(checkpointer=checkpointer)
