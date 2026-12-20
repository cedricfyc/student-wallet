"""The agent's action budget.

WHY IT EXISTS
    A small local model (e.g. 1B-3B parameters) can loop, hallucinate tool calls,
    or spam writes against a financial database. The budget is a hard ceiling
    enforced in Python BEFORE any model call or tool call executes, so the model
    cannot talk its way around it.

THE LIMITS (configured in ``common/config.py`` via ``BudgetPolicy``)
    turn_limit           credits per user query
    session_limit        credits per CLI/agent session
    max_steps_per_turn   model calls per user query (loop guard)
    max_writes_per_turn  write-tool calls per user query
    max_tokens_per_turn     model tokens (prompt + reply) per user query, 0 = no limit
    max_tokens_per_session  model tokens per CLI/agent session, 0 = no limit
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TypedDict

from StudentWallet.common.enum import ActionType


# ============================================================= data structures
class BudgetExceeded(Exception):
    """Raised when an action would exceed a configured budget limit.

    Attributes:
        scope: Which limit was hit: ``"turn"``, ``"session"``, ``"steps"``, ``"writes"``,
            ``"turn_tokens"``, or ``"session_tokens"``.
    """

    def __init__(self, scope: str, message: str) -> None:
        super().__init__(message)
        self.scope = scope


@dataclass(frozen=True)
class BudgetPolicy:
    """Static credit and step ceilings (defaults are overridden by env vars in ``config.py``)."""

    turn_limit: int = 30
    session_limit: int = 300
    max_steps_per_turn: int = 8
    max_writes_per_turn: int = 3
    llm_call_cost: int = 1
    max_tokens_per_turn: int = 100_000
    max_tokens_per_session: int = 1_000_000

    @classmethod
    def from_settings(cls, settings) -> "BudgetPolicy":
        """Build a ``BudgetPolicy`` from a validated ``Settings`` instance."""
        return cls(
            turn_limit=settings.turn_budget,
            session_limit=settings.session_budget,
            max_steps_per_turn=settings.max_steps_per_turn,
            max_writes_per_turn=settings.max_writes_per_turn,
            llm_call_cost=settings.llm_call_cost,
            max_tokens_per_turn=settings.max_tokens_per_turn,
            max_tokens_per_session=settings.max_tokens_per_session,
        )


class LedgerEntry(TypedDict):
    """One line of spending history stored as a JSON-serializable dict in ``AgentState``."""

    turn: str               # turn id: which user query caused the spend
    session: str            # session id: which agent session
    reason: str             # "llm_call" or "tool:<tool name>"
    cost: int               # credits spent
    action_type: str        # "llm" | "read" | "plan" | "write"
    ts: str                 # UTC ISO-8601 timestamp (for debugging and audits)
    tokens: int             # model tokens used (0 for tools)


class Usage(TypedDict):
    """Aggregated spend returned to callers via ``Reply.budget``."""

    turn: int      # credits spent in this turn
    session: int   # credits spent in this session
    steps: int     # model calls in this turn
    writes: int    # write-tool calls in this turn
    turn_tokens: int     # model tokens used in this turn
    session_tokens: int  # model tokens used in this session


# ================================================================ reading state
def usage(ledger: list[LedgerEntry], turn_id: str, session_id: str) -> Usage:
    """Summarise the ledger for one turn and one session."""
    in_session = [entry for entry in ledger if entry["session"] == session_id]
    in_turn = [entry for entry in in_session if entry["turn"] == turn_id]
    return {
        "turn": sum(entry["cost"] for entry in in_turn),
        "session": sum(entry["cost"] for entry in in_session),
        "steps": sum(entry["action_type"] == ActionType.LLM.value for entry in in_turn),
        "writes": sum(entry["action_type"] == ActionType.WRITE.value for entry in in_turn),
        "turn_tokens": sum(entry.get("tokens", 0) for entry in in_turn),
        "session_tokens": sum(entry.get("tokens", 0) for entry in in_session),
    }


def remaining(
    ledger: list[LedgerEntry],
    policy: BudgetPolicy,
    turn_id: str,
    session_id: str,
) -> Usage:
    """Return remaining credits, steps, writes, and tokens under ``policy``.

    A token limit of 0 means "no limit" and is reported as 0 remaining.
    """
    used = usage(ledger, turn_id, session_id)
    return {
        "turn": max(0, policy.turn_limit - used["turn"]),
        "session": max(0, policy.session_limit - used["session"]),
        "steps": max(0, policy.max_steps_per_turn - used["steps"]),
        "writes": max(0, policy.max_writes_per_turn - used["writes"]),
        "turn_tokens": max(0, policy.max_tokens_per_turn - used["turn_tokens"]),
        "session_tokens": max(0, policy.max_tokens_per_session - used["session_tokens"]),
    }


def tools_used(ledger: list[LedgerEntry], turn_id: str) -> list[str]:
    """Names of the tools that were charged (= approved and executed) in this turn."""
    return [
        entry["reason"].removeprefix("tool:")
        for entry in ledger
        if entry["turn"] == turn_id and entry["reason"].startswith("tool:")
    ]


# ==================================================================== charging
def _normalize_action_type(action_type: ActionType | str) -> ActionType:
    """Accept either an ``ActionType`` enum member or its string value."""
    if isinstance(action_type, ActionType):
        return action_type
    return ActionType(action_type)


def _check(used: Usage, policy: BudgetPolicy, cost: int, action_type: ActionType) -> None:
    """Raise ``BudgetExceeded`` if ONE more action of this type/cost is not allowed."""
    if action_type == ActionType.LLM and used["steps"] >= policy.max_steps_per_turn:
        raise BudgetExceeded(
            "steps",
            f"step limit reached ({policy.max_steps_per_turn} model calls for one request)",
        )
    if action_type == ActionType.WRITE and used["writes"] >= policy.max_writes_per_turn:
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


def check_tokens(
    ledger: list[LedgerEntry],
    policy: BudgetPolicy,
    turn_id: str,
    session_id: str,
    needed: int,
) -> None:
    """Raise ``BudgetExceeded`` if a model call needing up to ``needed`` tokens may not run.

    ``needed`` is the prompt size plus the longest allowed reply, so a call that
    starts cannot push usage past the limit.
    """
    used = usage(ledger, turn_id, session_id)
    for scope, label, limit in (
        ("turn_tokens", "one request", policy.max_tokens_per_turn),
        ("session_tokens", "this session", policy.max_tokens_per_session),
    ):
        if limit and used[scope] + needed > limit:
            raise BudgetExceeded(
                scope,
                f"token limit for {label} reached ({used[scope]}/{limit} tokens used, "
                f"next model call needs up to {needed})",
            )


def charge(
    ledger: list[LedgerEntry],
    policy: BudgetPolicy,
    turn_id: str,
    session_id: str,
    items: list[tuple[str, int, ActionType | str]],
) -> list[LedgerEntry]:
    """Validate and price a batch of actions atomically (all-or-nothing)."""
    used = usage(ledger=ledger, turn_id=turn_id, session_id=session_id)
    entries: list[LedgerEntry] = []

    for reason, cost, raw_action_type in items:
        if cost < 0:
            raise ValueError(f"Action cost cannot be negative: {reason!r} ({cost})")
        action_type = _normalize_action_type(raw_action_type)

        _check(used=used, policy=policy, cost=cost, action_type=action_type)

        used["turn"] += cost
        used["session"] += cost
        used["steps"] += int(action_type == ActionType.LLM)
        used["writes"] += int(action_type == ActionType.WRITE)

        entries.append(
            {
                "turn": turn_id,
                "session": session_id,
                "reason": reason,
                "cost": cost,
                "action_type": action_type.value,
                "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "tokens": 0,  # filled in after the model replies
            }
        )
    return entries