"""Interactive CLI:  python -m studentwallet.cli [--resume] [--no-db]"""
from __future__ import annotations

import argparse
import dataclasses
import json

from studentwallet.agent import create_agent
from studentwallet.config import Settings


def cli_confirm(request: dict) -> bool:
    args = json.dumps(request["args"], ensure_ascii=False)
    answer = input(f"\n[approval] {request['tool']} ({request['kind']}, cost {request['cost']}) "
                   f"args={args}\nAllow? [y/N] ")
    return answer.strip().lower() in ("y", "yes")


def main() -> None:
    parser = argparse.ArgumentParser(description="StudentWallet agent")
    parser.add_argument("--resume", action="store_true", help="continue the persistent thread")
    parser.add_argument("--no-db", action="store_true", help="in-memory persistence only")
    opts = parser.parse_args()

    settings = Settings.from_env()
    if opts.no_db:
        settings = dataclasses.replace(settings, database_url=None)

    agent = create_agent(settings, confirm=cli_confirm, resume=opts.resume)
    print("StudentWallet ready. /remember <fact> stores a fact; /quit exits.")
    try:
        while True:
            try:
                text = input("\nyou> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not text:
                continue
            if text in ("/quit", "/exit"):
                break
            if text.startswith("/remember "):
                agent.memory.remember(settings.student_id, text[len("/remember "):].strip())
                print("Saved.")
                continue
            reply = agent.ask(text)
            print(f"\nwallet> {reply.text}")
            b = reply.budget
            print(f"  [{reply.stop_reason}; tools: {', '.join(reply.tools_used) or '-'}; "
                  f"turn {b['turn']}, session {b['session']}, steps {b['steps']}, writes {b['writes']}]")
    finally:
        agent.close()


if __name__ == "__main__":
    main()
