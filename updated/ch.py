"""Check StudentWallet with your REAL model and database.

Put this file in the student-wallet folder (next to .env) and run:

    python check_real_model.py

It uses a temporary test student and deletes it at the end. Your own data is not touched.
"""

import sys
import uuid
from dataclasses import replace

from StudentWallet.agent.agent import create_agent
from StudentWallet.common.config import Settings
from StudentWallet.expansions.bank_simulation import SimulatedBank
from StudentWallet.expansions.finance_services import FinanceService
from StudentWallet.expansions.postgresql_database import get_database

results = []


def check(name, passed, detail):
    results.append(passed)
    print(f"  {'PASS' if passed else 'FAIL'}  {name}: {detail}\n", flush=True)


def ask(agent, text):
    print(f"You: {text}", flush=True)
    reply = agent.ask(text)
    print(f"AI:  {reply.text}\n     tools used: {', '.join(reply.tools_used) or 'none'}", flush=True)
    if "model call failed" in reply.text:
        raise SystemExit("\nSTOPPED: the app cannot reach the model. Is the llama-server window open?")
    return reply


def main():
    settings = replace(Settings.from_env(), student_id=f"check-{uuid.uuid4()}", account_id=None)
    if settings.llm_provider == "openai":
        from StudentWallet.agent.openai_agent.openai_llm import load_openai_chat_model as load
    else:
        from StudentWallet.agent.llm import load_chat_model as load
    print("Starting. Each answer can take a minute or more on a CPU.\n", flush=True)
    model = load(settings)

    answer = {"approve": True}
    agent = create_agent(settings, model=model, confirm=lambda request: answer["approve"])
    db = get_database(settings)
    bank = SimulatedBank(db)

    def balance():
        # Read from the database, not from what the AI says.
        return bank.get_account_balance(settings.student_id)["balance"]

    try:
        ask(agent, "I earned 500 from my job today. Please record it.")
        check("Income is saved", balance() == 500, f"database balance {balance()}, expected 500")

        ask(agent, "I spent 5 on food today. Please record it.")
        check("Expense lowers the balance", balance() == 495, f"database balance {balance()}, expected 495")

        answer["approve"] = False
        before = balance()
        ask(agent, "I spent 20 on books today. Please record it.")
        check("Declined expense is not saved", balance() == before, f"database balance {balance()}, expected {before}")
        answer["approve"] = True

        limit = FinanceService(bank).calculate_daily_spending_limit(
            settings.student_id, None, timezone=settings.timezone
        )["safe_daily_spending_limit"]
        reply = ask(agent, "How much can I safely spend per day until the end of this month?")
        check(
            "Planning tool gives the right number",
            "calculate_daily_spending_limit" in reply.tools_used
            and f"{limit:.2f}" in reply.text.replace(",", "."),
            f"expected {limit:.2f} in the answer",
        )

        limited = create_agent(replace(settings, max_tokens_per_turn=100), model=model)
        reply = ask(limited, "What is my balance?")
        check("Token limit stops the AI", reply.stop_reason == "budget", f"status {reply.stop_reason}, expected budget")

        events = agent.memory.session_events(settings.student_id, int(agent.session_id))
        kinds = {event["event_type"] for event in events}
        check(
            "Steps are recorded for the trace viewer",
            {"user_query", "model_output", "tool_call", "tool_result"} <= kinds,
            f"{len(events)} steps recorded",
        )
    finally:
        db.execute("DELETE FROM agent_sessions WHERE student_id = %s", (settings.student_id,))
        db.execute("DELETE FROM bank_accounts WHERE student_id = %s", (settings.student_id,))
        db.close()

    print(f"RESULT: {sum(results)} of {len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())