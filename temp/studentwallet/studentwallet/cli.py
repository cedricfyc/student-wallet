"""Command-line interface.

    python -m studentwallet --init-db          create the PostgreSQL tables
    python -m studentwallet                    chat with the real model
    python -m studentwallet --resume           ...and remember earlier chats
    python -m studentwallet --demo --no-db     smoke test, no model, no database

Inside the chat:  /budget  show credits   /help   /quit
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from studentwallet.config import Settings
from studentwallet.graph import ConfirmFn
from studentwallet.tools.registry import ToolSpec

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "schema.sql"


def ask_user_to_confirm(spec: ToolSpec, arguments: dict) -> bool:
    """Human-in-the-loop gate for risky tools (modify/remove/set_budget...)."""
    print(f"\n  The assistant wants to run: {spec.name}")
    print(f"  with: {json.dumps(arguments, ensure_ascii=False)}")
    return input("  Allow this? [y/N] ").strip().lower() in ("y", "yes")


def _demo_model():
    """Scripted model: calls one (unimplemented) tool, then answers."""
    from studentwallet.llm import ScriptedChatModel

    return ScriptedChatModel([
        "<tool_call>\n<name>retrieve_todays_expenses</name>\n"
        "<arguments><account_id>1</account_id></arguments>\n</tool_call>",
        "(demo) The tool replied that it is not implemented yet - "
        "the agent loop, budget and logging all work.",
    ])


def _print_budget(summary: dict) -> None:
    print(f"  [budget] turn {summary['turn_spent']}/{summary['turn_limit']} | "
          f"session {summary['session_spent']}/{summary['session_limit']} | "
          f"model calls {summary['steps_this_turn']} | writes {summary['writes_this_turn']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="studentwallet", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--init-db", action="store_true", help="create tables, then exit")
    parser.add_argument("--no-db", action="store_true",
                        help="keep the long-term log in memory (nothing is saved)")
    parser.add_argument("--resume", action="store_true",
                        help="load earlier conversations from long-term memory")
    parser.add_argument("--demo", action="store_true",
                        help="use a scripted fake model instead of the GGUF file")
    args = parser.parse_args(argv)

    settings = Settings.from_env()

    if args.init_db:
        from studentwallet.database import get_database
        get_database(settings).init_schema(SCHEMA_PATH)
        print(f"Schema created from {SCHEMA_PATH}")
        return 0

    from studentwallet.agent import create_agent

    confirm: ConfirmFn = ask_user_to_confirm
    agent = create_agent(
        settings,
        use_database=not args.no_db,
        model=_demo_model() if args.demo else None,
        confirm=confirm,
        resume=args.resume,
    )

    print("StudentWallet - type a question, /help for commands, /quit to leave.")
    while True:
        try:
            text = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text in ("/quit", "/exit"):
            break
        if text == "/help":
            print("  /budget  show remaining credits\n  /quit    leave")
            continue
        if text == "/budget":
            _print_budget(agent.runtime.budget.summary())
            continue

        reply = agent.ask(text)
        print(f"\nwallet> {reply.text}")
        if reply.tools_used:
            print(f"  [tools] {', '.join(reply.tools_used)}")
        _print_budget(reply.budget)
    return 0
