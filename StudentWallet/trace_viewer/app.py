"""Read-only Flask page showing every step the agent took.

Runs separately from the agent, so it needs DATABASE_URL and STUDENT_ID but no model::

    python -m StudentWallet.trace_viewer            # http://127.0.0.1:5001
    python -m StudentWallet.trace_viewer --port 5050
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Optional

from flask import Flask, jsonify, render_template

from StudentWallet.agent.agent import SCHEMA_PATH
from StudentWallet.common.config import Settings
from StudentWallet.common.enum import EventType
from StudentWallet.expansions.memory import PostgresLongTermMemory
from StudentWallet.expansions.postgresql_database import get_database

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def group_turns(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group a session's events into one entry per user request, with totals."""
    turns: dict[str, dict[str, Any]] = {}
    for event in events:
        payload = event["payload"]
        turn = turns.setdefault(
            event["turn_id"],
            {
                "turn_id": event["turn_id"],
                "question": "",
                "stop_reason": None,
                "started_at": event["created_at"],
                "cost": 0,
                "tokens": 0,
                "errors": 0,
                "events": [],
            },
        )
        kind = event["event_type"]
        if kind == EventType.USER_QUERY.value:
            turn["question"] = payload.get("content", "")
        elif kind == EventType.BUDGET.value:
            turn["stop_reason"] = payload.get("stop_reason")
        tokens = payload.get("tokens") or {}
        turn["tokens"] += tokens.get("input", 0) + tokens.get("output", 0)
        turn["cost"] += event["cost"]
        turn["errors"] += int(kind == EventType.ERROR.value or bool(payload.get("is_error")))
        turn["duration_s"] = round(
            (event["created_at"] - turn["started_at"]).total_seconds(), 2
        )
        turn["events"].append(
            {
                "id": event["id"],
                "type": kind,
                "cost": event["cost"],
                "offset_s": turn["duration_s"],
                "payload": payload,
            }
        )
    for turn in turns.values():
        turn["started_at"] = turn["started_at"].isoformat()
    return list(turns.values())


def create_app(settings: Optional[Settings] = None) -> Flask:
    settings = settings or Settings.from_env()
    db = get_database(settings)
    db.init_schema(SCHEMA_PATH)
    memory = PostgresLongTermMemory(db)
    app = Flask(__name__, template_folder=str(TEMPLATES_DIR))

    @app.get("/")
    def index():
        return render_template("index.html", student_id=settings.student_id)

    @app.get("/api/sessions")
    def api_sessions():
        rows = memory.sessions(settings.student_id)
        for row in rows:
            row["started_at"] = row["started_at"].isoformat()
            row["ended_at"] = row["ended_at"].isoformat() if row["ended_at"] else None
        return jsonify({"sessions": rows})

    @app.get("/api/sessions/<int:session_id>")
    def api_session(session_id: int):
        events = memory.session_events(settings.student_id, session_id)
        return jsonify({"turns": group_turns(events)})

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="StudentWallet.trace_viewer")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5001, help="Bind port (default: 5001)")
    args = parser.parse_args(argv)

    try:
        app = create_app()
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1
    app.run(host=args.host, port=args.port, debug=False, threaded=True)
    return 0
