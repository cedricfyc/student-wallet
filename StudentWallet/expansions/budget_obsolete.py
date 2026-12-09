"""The agent's action budget.

WHY THIS EXISTS
---------------
A 1B-parameter model can loop, hallucinate tool calls or spam write operations
on a real financial database. The budget is a hard, code-enforced ceiling on
what the agent may do. The model cannot talk its way around it, because the
check happens in Python *before* any model call or tool call is executed.

HOW IT WORKS
------------
Everything the agent does costs "credits":

    * every model call ........ `llm_call_cost`   (default 1)
    * a read tool ............. 1   (set per tool, see tools/registry.py)
    * a planning tool ......... 3
    * a write tool ............ 5

Four independent limits are enforced (all configurable, see config.py):

    1. turn_limit          credits per user query
    2. session_limit       credits per CLI session
    3. max_steps_per_turn  number of model calls per user query (loop guard)
    4. max_writes_per_turn number of write-tool calls per user query

When any limit would be exceeded, `BudgetExceeded` is raised and the graph
stops the turn with an explanation. Nothing is partially charged: a charge
either succeeds completely or raises.

This module has NO dependencies on the rest of the project, so it is easy to
unit-test and to reuse.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from StudentWallet.agent.state import AgentState


class BudgetExceeded(Exception):
    """
    Raise when an action would break the agent's budget limits

    Attributes:
        scope: which limit was hit: "turn", "session", "steps" or "writes"
    """
    def __init__(self, scope: str, message: str):
        super().__init__(message)
        self.scope = scope


@dataclass(frozen=True)
# Static limits, no changing
class BudgetPolicy:
    """Built from Settings retrieved"""
    turn_limit: int = 30
    session_limit: int = 300
    max_steps_per_turn: int = 8
    max_writes_per_turn: int = 3
    llm_call_cost: int = 1


@dataclass(frozen=True)
class LedgerEntry:
    """One line of the spending history (useful for debugging / auditing)."""
    reason: str
    cost: int
    turn_spent: int
    session_spent: int
    timestamp: str


@dataclass
class AgentBudget:
    """
    Tracks spending against the budget policy, BudgetPolicy

    Typical use:
        budget.start_turn()                    # when a new user query arrives
        budget.charge_llm_call()               # before every model call
        budget.check_tool(cost, is_write)      # before asking the user to confirm
        budget.charge_tool("add_expense", cost, is_write)   # before running it
    """
    policy: BudgetPolicy
    session_spent: int = 0
    turn_spent: int = 0
    steps_this_turn: int = 0
    writes_this_turn: int = 0
    ledger: list[LedgerEntry] = field(default_factory=list)

    def start_turn(self) -> None:
        """Reset the pre-turn counters. The session counter keeps running."""
        self.turn_spent = 0
        self.writes_this_turn = 0
        self.steps_this_turn = 0

    # ================= READ-ONLY ================= #
    @property
    # Function to obtain properties
    def turn_remaining(self) -> int:
        """The remaining budget credits in a given run"""
        return self.policy.turn_limit - self.turn_spent

    @property
    def session_remaining(self) -> int:
        """The remaining budget credits in a given session"""
        return self.policy.session_limit - self.session_spent

    def can_afford(self, cost: int) -> bool:
        """True if `cost` credits fit in both the turn and session budget."""
        return cost <= self.turn_remaining and cost <= self.session_remaining

    def summary(self) -> dict[str, Any]:
        """
        Snapshot for logging and for the CLI status line.
        :return: dict[properties, current values]
        """
        return {
            "turn_spent": self.turn_spent,
            "turn_limit": self.policy.turn_limit,
            "session_spent": self.session_spent,
            "session_limit": self.policy.session_limit,
            "steps_this_turn": self.steps_this_turn,
            "writes_this_turn": self.writes_this_turn,
        }

    # ================= CHARGING ================= #
    def charge_llm_call(self) -> int:
        """
        Charge one model call. Also enforces the max steps loop guard.

        :return: Cost that was charged
        """
        if self.steps_this_turn >= self.policy.max_steps_per_turn:
            raise BudgetExceeded(
                scope="steps",
                message=f"step limit reached ({self.policy.max_steps_per_turn} model "
                "calls for one request)",
            )
        cost = self.policy.llm_call_cost
        self._ensure_affordable(cost)
        self.steps_this_turn += 1
        self._spend(cost, reason="llm_call")
        return cost


    def check_tool(self, cost: int, is_write: bool) -> None:
        """Raise BudgetExceeded if a tool call would not be allowed.

        Does NOT charge anything. Call this first, then (for tools that need
        it) ask the user to confirm, then call `charge_tool`. That way a
        declined confirmation costs nothing.
        """
        self._ensure_affordable(cost)
        if is_write and self.writes_this_turn >= self.policy.max_writes_per_turn:
            raise BudgetExceeded(
                scope="writes",
                message=f"write limit reached ({self.policy.max_writes_per_turn} "
                        f"database changes for one turn/request"
            )


    def charge_tool(self, name: str, cost: int, is_write: bool) -> None:
        """Charge a tool call (re-checks the limits, then spends)"""
        self.check_tool(cost, is_write)
        if is_write:
            self.writes_this_turn += 1
        self._spend(cost, reason=f"tool used: {name}")

    # ================= INTERNAL METHODS ================= #
    def _ensure_affordable(self, cost: int) -> None:
        if cost > self.turn_remaining:
            raise BudgetExceeded(
                "turn",
                f"turn budget exhausted ({self.turn_spent}/"
                f"{self.policy.turn_limit} credits used, next action costs {cost})",
            )
        if cost > self.session_remaining:
            raise BudgetExceeded(
                "session",
                f"session budget exhausted ({self.session_spent}/"
                f"{self.policy.session_limit} credits used, next action costs {cost})",
            )

    def _spend(self, cost: int, reason: str) -> None:
        self.turn_spent += cost
        self.session_spent += cost
        self.ledger.append(
            LedgerEntry(
                reason=reason,
                cost=cost,
                turn_spent=self.turn_spent,
                session_spent=self.session_spent,
                timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
        )


def budget_message(error: BudgetExceeded, state: AgentState) -> str:
    done = state.get("tools_used", [])
    what = f" Actions completed so far: {', '.join(done)}." if done else ""
    return (f"I had to stop because of my action budget: {error}.{what} "
            "You can ask again to continue.")