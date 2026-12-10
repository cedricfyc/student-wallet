"""Simple, functional Flask local web GUI for testing StudentWallet.

Run from the parent directory containing ``StudentWallet/``::

    python -m StudentWallet.web
    # or with custom host/port/strict mode:
    python -m StudentWallet.web --port 5050 --strict
"""

from __future__ import annotations

import argparse
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from flask import Flask, jsonify, render_template, request
from langchain_core.messages import AIMessage, HumanMessage

from StudentWallet.agent.agent import Agent, Reply, create_agent
from StudentWallet.common.config import Settings
from StudentWallet.tools import ALL_TOOLS
from StudentWallet.tools.example_tools import DEMO_TOOLS
from StudentWallet.tools.memory import InMemoryLongTermMemory, PostgresLongTermMemory


class RuleBasedDemoModel:
    """Zero-dependency fallback model used when ``MODEL_PATH`` is unset and demo
    mode is enabled, letting you test the full LangGraph + XML tool + human
    approval + budget flow in the browser without a local GGUF file.
    """

    def invoke(self, messages) -> AIMessage:
        last = messages[-1]
        text = str(last.content)

        if isinstance(last, HumanMessage) and text.startswith("<tool_response"):
            if '"status": "cancelled"' in text:
                return AIMessage(
                    content="Understood — I cancelled that operation and will not retry it."
                )
            return AIMessage(content="Here is what I found from your wallet:\n" + text)

        lower = text.lower()
        spend_match = re.search(
            r"(?:spent|spend|add|log|record|paid)\s+(\d+(?:\.\d+)?)\s*(?:eur|€|\$|usd)?\s*(?:on|for)?\s*([a-zA-Z0-9_-]+)?",
            lower,
        )
        if spend_match:
            amount = float(spend_match.group(1))
            category = spend_match.group(2) or "general"
            xml = (
                f'<function name="add_expense">\n'
                f'  <param name="amount">{amount}</param>\n'
                f'  <param name="category">{category}</param>\n'
                f'  <param name="note">{text}</param>\n'
                f"</function>"
            )
            return AIMessage(content=xml)

        if any(k in lower for k in ("balance", "how much money", "left in my wallet")):
            return AIMessage(content='<function name="get_wallet_balance"></function>')

        if any(k in lower for k in ("expense", "expenses", "spent", "transactions", "history")):
            return AIMessage(content='<function name="list_recent_expenses"></function>')

        plan_match = re.search(r"(?:budget|plan|forecast)\D*(\d+(?:\.\d+)?)", lower)
        if plan_match:
            limit_val = float(plan_match.group(1))
            xml = (
                f'<function name="analyze_spending_plan">\n'
                f'  <param name="monthly_budget">{limit_val}</param>\n'
                f"</function>"
            )
            return AIMessage(content=xml)

        return AIMessage(
            content=(
                "Demo mode is active (no local GGUF MODEL_PATH loaded). Try asking:\n"
                "- 'What is my wallet balance?'\n"
                "- 'Show my recent expenses'\n"
                "- 'I spent 12.50 on lunch' (triggers human-in-the-loop confirmation!)\n"
                "- 'Check my spending against a 100 EUR budget'"
            )
        )


@dataclass
class _TurnSession:
    """Bridges a background ``agent.ask()`` call with browser HTTP requests."""

    turn_token: str
    user_message: str
    state: str = "running"  # "running" | "interrupt" | "done" | "error"
    interrupt_payload: Optional[dict[str, Any]] = None
    decision: Optional[bool] = None
    reply: Optional[Reply] = None
    error: Optional[str] = None
    wait_for_ui: threading.Event = field(default_factory=threading.Event)
    wait_for_user: threading.Event = field(default_factory=threading.Event)


class WebAgentController:
    """Thread-safe controller owning one ``Agent`` instance and active turn state."""

    def __init__(self, agent: Agent, *, using_demo_model: bool, using_demo_tools: bool) -> None:
        self.agent = agent
        self.using_demo_model = using_demo_model
        self.using_demo_tools = using_demo_tools
        self._lock = threading.Lock()
        self._active_turn: Optional[_TurnSession] = None
        self._last_budget: dict[str, int] = {"turn": 0, "session": 0, "steps": 0, "writes": 0}
        self._history: list[dict[str, Any]] = []

    def start_turn(self, message: str) -> dict[str, Any]:
        with self._lock:
            if self._active_turn and self._active_turn.state in ("running", "interrupt"):
                return {"status": "busy", "error": "Another turn is currently awaiting completion."}

            turn = _TurnSession(turn_token=str(uuid.uuid4()), user_message=message)
            self._active_turn = turn
            self._history.append({"role": "user", "text": message})

        def _confirm_hook(payload: dict[str, Any]) -> bool:
            turn.interrupt_payload = payload
            turn.state = "interrupt"
            turn.wait_for_user.clear()
            turn.wait_for_ui.set()
            turn.wait_for_user.wait()
            decision = bool(turn.decision)
            turn.interrupt_payload = None
            turn.state = "running"
            turn.wait_for_ui.clear()
            return decision

        def _worker() -> None:
            previous_confirm = self.agent.confirm
            self.agent.confirm = _confirm_hook
            try:
                reply = self.agent.ask(message)
                turn.reply = reply
                turn.state = "done"
                self._last_budget = dict(reply.budget)
                self._history.append(
                    {
                        "role": "assistant",
                        "text": reply.text,
                        "stop_reason": reply.stop_reason,
                        "tools_used": reply.tools_used,
                        "budget": dict(reply.budget),
                        "turn_id": reply.turn_id,
                    }
                )
            except Exception as exc:
                turn.error = str(exc)
                turn.state = "error"
            finally:
                self.agent.confirm = previous_confirm
                turn.wait_for_ui.set()

        threading.Thread(target=_worker, daemon=True).start()
        turn.wait_for_ui.wait(timeout=120)
        return self._serialize_turn(turn)

    def resolve_interrupt(self, turn_token: str, approved: bool) -> dict[str, Any]:
        with self._lock:
            turn = self._active_turn
            if not turn or turn.turn_token != turn_token or turn.state != "interrupt":
                return {"status": "invalid", "error": "No matching confirmation prompt is pending."}
            turn.decision = bool(approved)
            turn.wait_for_user.set()

        turn.wait_for_ui.wait(timeout=120)
        return self._serialize_turn(turn)

    def _serialize_turn(self, turn: _TurnSession) -> dict[str, Any]:
        if turn.state == "interrupt":
            return {
                "status": "interrupt",
                "turn_token": turn.turn_token,
                "interrupt": turn.interrupt_payload,
            }
        if turn.state == "done" and turn.reply is not None:
            return {
                "status": "done",
                "turn_token": turn.turn_token,
                "reply": {
                    "text": turn.reply.text,
                    "turn_id": turn.reply.turn_id,
                    "stop_reason": turn.reply.stop_reason,
                    "budget": dict(turn.reply.budget),
                    "tools_used": list(turn.reply.tools_used),
                },
            }
        return {
            "status": "error",
            "turn_token": turn.turn_token,
            "error": turn.error or "Turn failed unexpectedly.",
        }

    def status_snapshot(self) -> dict[str, Any]:
        tools_info = []
        for t in ALL_TOOLS or DEMO_TOOLS:
            meta = getattr(t, "metadata", None) or {}
            tools_info.append(
                {
                    "name": t.name,
                    "kind": meta.get("kind", "read"),
                    "cost": meta.get("cost", 0),
                    "confirm": bool(meta.get("confirm", False)),
                    "description": getattr(t, "description", ""),
                }
            )

        events: list[dict[str, Any]] = []
        mem = self.agent.memory
        if isinstance(mem, (InMemoryLongTermMemory, PostgresLongTermMemory)):
            try:
                events = mem.recent_events(self.agent.session_id, limit=25)
            except Exception:
                events = []

        return {
            "student_id": self.agent.settings.student_id,
            "account_id": self.agent.settings.account_id,
            "currency": self.agent.settings.default_currency,
            "timezone": self.agent.settings.timezone,
            "session_id": self.agent.session_id,
            "thread_id": self.agent.thread_id,
            "database_connected": bool(self.agent.settings.database_url),
            "using_demo_model": self.using_demo_model,
            "using_demo_tools": self.using_demo_tools,
            "policy": {
                "turn_limit": self.agent.policy.turn_limit,
                "session_limit": self.agent.policy.session_limit,
                "max_steps_per_turn": self.agent.policy.max_steps_per_turn,
                "max_writes_per_turn": self.agent.policy.max_writes_per_turn,
                "llm_call_cost": self.agent.policy.llm_call_cost,
            },
            "budget": self._last_budget,
            "facts": self.agent.facts(limit=15),
            "tools": tools_info,
            "events": events,
            "history": self._history,
        }


def create_app(
    settings: Optional[Settings] = None,
    *,
    agent: Optional[Agent] = None,
    use_demo_if_unconfigured: bool = True,
    resume: bool = False,
) -> Flask:
    """Create and configure the Flask web application."""
    app = Flask(__name__, template_folder="templates")

    using_demo_model = False
    using_demo_tools = False

    if agent is None:
        if settings is None:
            if os.getenv("STUDENT_ID", "").strip():
                settings = Settings.from_env()
            elif use_demo_if_unconfigured:
                settings = Settings(student_id="demo-student")
            else:
                settings = Settings.from_env()

        model = None
        if not settings.model_path and use_demo_if_unconfigured:
            model = RuleBasedDemoModel()
            using_demo_model = True

        tools = list(ALL_TOOLS) if ALL_TOOLS else None
        if not tools and use_demo_if_unconfigured:
            tools = list(DEMO_TOOLS)
            using_demo_tools = True

        agent = create_agent(
            settings=settings,
            model=model,
            tools=tools,
            resume=resume,
        )

    controller = WebAgentController(
        agent,
        using_demo_model=using_demo_model,
        using_demo_tools=using_demo_tools,
    )
    app.extensions["wallet_controller"] = controller

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/status")
    def api_status():
        return jsonify(controller.status_snapshot())

    @app.post("/api/chat")
    def api_chat():
        data = request.get_json(silent=True) or {}
        message = str(data.get("message", "")).strip()
        if not message:
            return jsonify({"status": "error", "error": "Message cannot be empty."}), 400
        result = controller.start_turn(message)
        code = 409 if result.get("status") == "busy" else 200
        return jsonify(result), code

    @app.post("/api/confirm")
    def api_confirm():
        data = request.get_json(silent=True) or {}
        turn_token = str(data.get("turn_token", "")).strip()
        approved = bool(data.get("approved", False))
        result = controller.resolve_interrupt(turn_token, approved)
        code = 400 if result.get("status") == "invalid" else 200
        return jsonify(result), code

    @app.post("/api/facts")
    def api_add_fact():
        data = request.get_json(silent=True) or {}
        fact = str(data.get("fact", "")).strip()
        if not fact:
            return jsonify({"error": "Fact cannot be empty."}), 400
        controller.agent.remember(fact)
        return jsonify({"facts": controller.agent.facts(limit=15)})

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="StudentWallet.web")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5000, help="Bind port (default: 5000)")
    parser.add_argument("--resume", action="store_true", help="Resume persistent student thread.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Require real MODEL_PATH and registered tools (disable demo fallback).",
    )
    args = parser.parse_args(argv)

    app = create_app(use_demo_if_unconfigured=not args.strict, resume=args.resume)
    try:
        app.run(host=args.host, port=args.port, debug=False, threaded=True)
    finally:
        ctrl: WebAgentController = app.extensions["wallet_controller"]
        ctrl.agent.close()
    return 0