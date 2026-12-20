"""Interactive CLI for StudentWallet (run with: python -m StudentWallet [--resume])."""

from __future__ import annotations

import argparse
import json
import sys

from StudentWallet.agent.agent import create_agent
from StudentWallet.common.config import Settings


def cli_confirm(request: dict) -> dict:
    """Terminal approval prompt supporting rejection feedback for tool revision."""
    if request.get("type") == "tool_error":
        print(f"\n[Tool error] {request.get('tool', 'unknown')}")
        print(f"  Details: {json.dumps(request.get('errors', request), ensure_ascii=False)}")
        try:
            fb = input("  Optional feedback to help fix call (Enter to auto-retry): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            fb = ""
        return {"approved": False, "feedback": fb}

    tool_name = request.get("tool", "unknown")
    kind = request.get("kind", "write")
    cost = request.get("cost", 0)
    args_json = json.dumps(request.get("args", {}), ensure_ascii=False)

    print(f"\n[Confirmation required] Tool: {tool_name} ({kind}, cost {cost})")
    print(f"  Arguments: {args_json}")
    try:
        answer = input("  Approve this operation? [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return {"approved": False, "feedback": ""}

    if answer in ("y", "yes"):
        return {"approved": True, "feedback": ""}

    try:
        feedback = input(
            "  Rejected. Enter feedback to modify the tool call (or press Enter to cancel): "
        ).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        feedback = ""

    return {"approved": False, "feedback": feedback}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="StudentWallet")
    parser.add_argument("--resume", action="store_true", help="Resume persistent student thread.")
    parser.add_argument("--no-init-schema", action="store_true", help="Skip applying db/schema.sql.")
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env()
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    with create_agent(
        settings=settings,
        confirm=cli_confirm,
        resume=args.resume,
        init_schema=not args.no_init_schema,
    ) as agent:
        print("StudentWallet ready. Type a message, or /facts, /remember <fact>, /quit.\n")
        while True:
            try:
                user_input = input("You> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nClosing session...")
                break

            if not user_input:
                continue
            if user_input in ("/quit", "/exit"):
                break
            if user_input == "/facts":
                for fact in agent.facts():
                    print(f"  - {fact}")
                continue
            if user_input.startswith("/remember "):
                fact = user_input[len("/remember "):].strip()
                if fact:
                    agent.remember(fact)
                    print(f"Saved fact: {fact}")
                continue

            reply = agent.ask(user_input)
            tools_str = ", ".join(reply.tools_used) if reply.tools_used else "none"
            print(f"\nAssistant> {reply.text}")
            print(
                f"  [status={reply.stop_reason} | tools={tools_str} | "
                f"turn={reply.budget['turn']}/{agent.policy.turn_limit} | "
                f"session={reply.budget['session']}/{agent.policy.session_limit} | "
                f"tokens={reply.budget['turn_tokens']}]\n"
            )
    return 0