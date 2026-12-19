"""Simple, functional Flask local web_app GUI for testing StudentWallet.

Run from the parent directory containing ``StudentWallet/``::

    python -m StudentWallet.web_app
    # or with custom host/port/strict mode:
    python -m StudentWallet.web_app --port 5050 --strict
"""

from __future__ import annotations

import argparse
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from flask import Flask, jsonify, render_template, request

from StudentWallet.agent.agent import Agent, Reply, create_agent
from StudentWallet.common.config import Settings
from StudentWallet.expansions.memory import PostgresLongTermMemory
from StudentWallet.tools.tool_collection import ALL_TOOLS

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
POLL_TIMEOUT_S = 25.0


@dataclass
class _TurnSession:
    """Bridges a background ``agent.ask()`` call with browser HTTP requests."""

    turn_token: str
    user_message: str
    state: str = "running"  # "running" | "interrupt" | "done" | "error"
    interrupt_payload: Optional[dict[str, Any]] = None
    decision: Any = None
    reply: Optional[Reply] = None
    error: Optional[str] = None
    wait_for_ui: threading.Event = field(default_factory=threading.Event)
    wait_for_user: threading.Event = field(default_factory=threading.Event)


class WebAgentController:
    """Thread-safe controller owning one ``Agent`` instance and active turn state."""

    def __init__(self, agent: Agent) -> None:
        self.agent = agent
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

        def _confirm_hook(payload: dict[str, Any]) -> Any:
            with self._lock:
                turn.interrupt_payload = payload
                turn.state = "interrupt"
                turn.wait_for_user.clear()
                turn.wait_for_ui.set()
            turn.wait_for_user.wait()
            with self._lock:
                decision = turn.decision
                turn.decision = None
                turn.interrupt_payload = None
                turn.state = "running"
            return decision

        def _worker() -> None:
            previous_confirm = self.agent.confirm
            self.agent.confirm = _confirm_hook
            try:
                reply = self.agent.ask(message)
                with self._lock:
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
                with self._lock:
                    turn.error = str(exc)
                    turn.state = "error"
            finally:
                self.agent.confirm = previous_confirm
                turn.wait_for_ui.set()

        threading.Thread(target=_worker, daemon=True).start()
        turn.wait_for_ui.wait(timeout=POLL_TIMEOUT_S)
        return self._serialize_turn(turn)

    def poll_turn(self, turn_token: str, timeout: float = POLL_TIMEOUT_S) -> dict[str, Any]:
        with self._lock:
            turn = self._active_turn
            if not turn or turn.turn_token != turn_token:
                return {"status": "invalid", "error": "Unknown or expired turn token."}
            is_running = turn.state == "running"

        if is_running:
            turn.wait_for_ui.wait(timeout=timeout)
        return self._serialize_turn(turn)

    def resolve_interrupt(
        self, turn_token: str, approved: bool, feedback: str = ""
    ) -> dict[str, Any]:
        with self._lock:
            turn = self._active_turn
            if not turn or turn.turn_token != turn_token or turn.state != "interrupt":
                return {"status": "invalid", "error": "No matching confirmation prompt is pending."}
            turn.decision = {
                "approved": bool(approved),
                "feedback": feedback.strip(),
            }
            turn.state = "running"
            turn.wait_for_ui.clear()
            turn.wait_for_user.set()

        turn.wait_for_ui.wait(timeout=POLL_TIMEOUT_S)
        return self._serialize_turn(turn)

    def _serialize_turn(self, turn: _TurnSession) -> dict[str, Any]:
        with self._lock:
            if turn.state == "running":
                return {
                    "status": "running",
                    "turn_token": turn.turn_token,
                }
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
        for t in ALL_TOOLS:
            meta = getattr(t, "metadata", None) or {}
            tools_info.append(
                {
                    "name": t.name,
                    "kind": meta.get("kind", "read"),
                    "cost": meta.get("cost"),
                    "confirm": bool(meta.get("confirm", False)),
                    "description": getattr(t, "description", ""),
                }
            )

        events: list[dict[str, Any]] = []
        mem = self.agent.memory
        if isinstance(mem, PostgresLongTermMemory):
            try:
                events = mem.recent_events(self.agent.session_id, limit=25)
            except Exception:
                events = []

        with self._lock:
            last_budget = dict(self._last_budget)
            history = list(self._history)
            active = self._active_turn
            active_turn = None
            if active and active.state == "interrupt":
                active_turn = {
                    "status": "interrupt",
                    "turn_token": active.turn_token,
                    "interrupt": active.interrupt_payload,
                }
            elif active and active.state == "running":
                active_turn = {
                    "status": "running",
                    "turn_token": active.turn_token,
                }

        return {
            "student_id": self.agent.settings.student_id,
            "account_id": self.agent.settings.account_id,
            "currency": self.agent.settings.default_currency,
            "timezone": self.agent.settings.timezone,
            "session_id": self.agent.session_id,
            "thread_id": self.agent.thread_id,
            "database_connected": bool(self.agent.settings.database_url),
            "policy": {
                "turn_limit": self.agent.policy.turn_limit,
                "session_limit": self.agent.policy.session_limit,
                "max_steps_per_turn": self.agent.policy.max_steps_per_turn,
                "max_writes_per_turn": self.agent.policy.max_writes_per_turn,
                "llm_call_cost": self.agent.policy.llm_call_cost,
                "max_tokens_per_turn": self.agent.policy.max_tokens_per_turn,
                "max_tokens_per_session": self.agent.policy.max_tokens_per_session,
            },
            "budget": last_budget,
            "facts": self.agent.facts(limit=15),
            "tools": tools_info,
            "events": events,
            "history": history,
            "active_turn": active_turn,
        }


def create_app(
    settings: Optional[Settings] = None,
    *,
    agent: Optional[Agent] = None,
    resume: bool = False,
) -> Flask:
    """Create and configure the Flask web_app application."""
    app = Flask(__name__, template_folder=str(TEMPLATES_DIR))

    if agent is None:
        settings = settings or Settings.from_env()
        tools = list(ALL_TOOLS) if ALL_TOOLS else None

        agent = create_agent(
            settings=settings,
            model=None,
            tools=tools,
            resume=resume,
        )

    controller = WebAgentController(agent)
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

    @app.get("/api/turn/<turn_token>")
    def api_poll_turn(turn_token: str):
        result = controller.poll_turn(turn_token)
        code = 404 if result.get("status") == "invalid" else 200
        return jsonify(result), code

    @app.post("/api/confirm")
    def api_confirm():
        data = request.get_json(silent=True) or {}
        turn_token = str(data.get("turn_token", "")).strip()
        approved = bool(data.get("approved", False))
        feedback = str(data.get("feedback", "")).strip()
        result = controller.resolve_interrupt(turn_token, approved, feedback)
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

    @app.post("/api/facts/delete")
    def api_delete_fact():
        data = request.get_json(silent=True) or {}
        controller.agent.forget(str(data.get("fact", "")))
        return jsonify({"facts": controller.agent.facts(limit=15)})

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="StudentWallet.web_app")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5000, help="Bind port (default: 5000)")
    parser.add_argument("--resume", action="store_true", help="Resume persistent student thread.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Require real MODEL_PATH and registered tools.",
    )
    args = parser.parse_args(argv)

    app = create_app(resume=args.resume)
    try:
        app.run(host=args.host, port=args.port, debug=False, threaded=True)
    finally:
        ctrl: WebAgentController = app.extensions["wallet_controller"]
        ctrl.agent.close()
    return 0