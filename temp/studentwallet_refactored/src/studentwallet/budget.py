"""The agent's action budget.

WHY IT EXISTS
    A 1B model can loop, hallucinate tool calls or spam writes on a financial
    database. The budget is a hard ceiling enforced in Python BEFORE any model
    call or tool call runs, so the model cannot talk its way around it.

THE IDEA IN ONE PARAGRAPH
    Every action costs "credits" (model call = 1, read tool = 1, plan tool = 3,
    write tool = 5 by default). Each spend is appended to a LEDGER: a plain list
    of dicts stored in the graph state (see AgentState.ledger in graph.py).
    Because the ledger is part of the state, the Postgres checkpointer saves it
    for free. There are NO counters to keep in sync: "how much has this turn
    spent?" is simply a sum over the ledger.

THE FOUR LIMITS (configured in config.py via BudgetPolicy)
    turn_limit           credits per user query
    session_limit        credits per CLI session
    max_steps_per_turn   model calls per user query (loop guard)
    max_writes_per_turn  write-tool calls per user query

HOW graph.py USES THIS MODULE
    entries = charge(ledger, policy, turn_id, session_id, [("llm_call", 1, "llm")])
    -> returns new ledger entries (the node puts them in the state), or raises
       BudgetExceeded and nothing is charged.

This module imports nothing from the rest of the project, so it is easy to test:
    charge([], BudgetPolicy(turn_limit=2), "t1", "s1", [("tool:x", 3, "plan")])
    # -> raises BudgetExceeded("turn", ...)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TypedDict

# The "kind" of an action. Tool kinds match ToolKind in tools/registry.py;
# LLM is for model calls.
LLM, READ, PLAN, WRITE = "llm", "read", "plan", "write"


# ============================================================= data structures
class BudgetExceeded(Exception):
    """An action would break a limit.

    `scope` says which one: "turn", "session", "steps" or "writes".
    """

    def __init__(self, scope: str, message: str):
        super().__init__(message)
        self.scope = scope


@dataclass(frozen=True)
class BudgetPolicy:
    """The static limits (the defaults are overridden by the env vars in config.py)."""

    turn_limit: int = 30
    session_limit: int = 300
    max_steps_per_turn: int = 8
    max_writes_per_turn: int = 3
    llm_call_cost: int = 1

    @classmethod
    def from_settings(cls, s) -> "BudgetPolicy":
        return cls(
            turn_limit=s.turn_budget,
            session_limit=s.session_budget,
            max_steps_per_turn=s.max_steps_per_turn,
            max_writes_per_turn=s.max_writes_per_turn,
            llm_call_cost=s.llm_call_cost,
        )


class LedgerEntry(TypedDict):
    """One line of spending history. Kept as a dict so the checkpointer can
    serialize it without any custom code."""

    turn: str      # turn id: which user query caused the spend
    session: str   # session id: which CLI run
    reason: str    # "llm_call" or "tool:<tool name>"
    cost: int      # credits spent
    kind: str      # LLM / READ / PLAN / WRITE
    ts: str        # UTC timestamp (for debugging and audits)


class Usage(TypedDict):
    """What has been spent so far. Also what `ask()` returns as `reply.budget`."""

    turn: int      # credits spent in this turn
    session: int   # credits spent in this session
    steps: int     # model calls in this turn
    writes: int    # write-tool calls in this turn


# ================================================================ reading state
def usage(ledger: list[LedgerEntry], turn_id: str, session_id: str) -> Usage:
    """Summarise the ledger for one turn / one session."""
    # The ledger keeps growing across resumed sessions, so only count entries
    # of the current session; then narrow to the current turn.
    in_session = [e for e in ledger if e["session"] == session_id]
    in_turn = [e for e in in_session if e["turn"] == turn_id]
    return {
        "turn": sum(e["cost"] for e in in_turn),
        "session": sum(e["cost"] for e in in_session),
        "steps": sum(e["kind"] == LLM for e in in_turn),
        "writes": sum(e["kind"] == WRITE for e in in_turn),
    }


def tools_used(ledger: list[LedgerEntry], turn_id: str) -> list[str]:
    """Names of the tools that were charged (= executed) in this turn."""
    return [
        e["reason"].removeprefix("tool:")
        for e in ledger
        if e["turn"] == turn_id and e["reason"].startswith("tool:")
    ]


# ================================================================== charging
def _check(used: Usage, policy: BudgetPolicy, cost: int, kind: str) -> None:
    """Raise BudgetExceeded if ONE more action of this kind/cost is not allowed."""
    if kind == LLM and used["steps"] >= policy.max_steps_per_turn:
        raise BudgetExceeded(
            "steps",
            f"step limit reached ({policy.max_steps_per_turn} model calls for one request)",
        )
    if kind == WRITE and used["writes"] >= policy.max_writes_per_turn:
        raise BudgetExceeded(
            "writes",
            f"write limit reached ({policy.max_writes_per_turn} database changes for one request)",
        )
    if used["turn"] + cost > policy.turn_limit:
        raise BudgetExceeded(
            "turn",
            f"turn budget exhausted ({used['turn']}/{policy.turn_limit} credits used, "
            f"next action costs {cost})",
        )
    if used["session"] + cost > policy.session_limit:
        raise BudgetExceeded(
            "session",
            f"session budget exhausted ({used['session']}/{policy.session_limit} credits used, "
            f"next action costs {cost})",
        )


def charge(
    ledger: list[LedgerEntry],
    policy: BudgetPolicy,
    turn_id: str,
    session_id: str,
    items: list[tuple[str, int, str]],
) -> list[LedgerEntry]:
    """Check and price a batch of actions. All-or-nothing.

    Args:
        ledger: the spending history so far (state["ledger"]).
        policy: the limits.
        turn_id / session_id: who is spending.
        items: the planned actions as (reason, cost, kind), e.g.
            [("tool:add_expense", 5, "write"), ("tool:get_balance", 1, "read")]

    Returns:
        The new ledger entries. The caller adds them to the state; this
        function itself changes nothing, so a refused batch leaves no trace.

    Raises:
        BudgetExceeded: if any action in the batch would break a limit.
    """
    used = usage(ledger, turn_id, session_id)   # running totals, updated below
    entries: list[LedgerEntry] = []

    for reason, cost, kind in items:
        _check(used, policy, cost, kind)        # raises -> nothing is returned

        # Later items in the same batch must see the cost of earlier ones.
        used["turn"] += cost
        used["session"] += cost
        used["steps"] += kind == LLM
        used["writes"] += kind == WRITE

        entries.append({
            "turn": turn_id,
            "session": session_id,
            "reason": reason,
            "cost": cost,
            "kind": kind,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
    return entries
