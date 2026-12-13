from __future__ import annotations

import json
from typing import Optional

from langgraph.prebuilt import ToolRuntime

from StudentWallet.common.config import Context
from StudentWallet.common.enum import ToolKind
from StudentWallet.expansions.bank_simulation import SimulatedBank
from StudentWallet.expansions.postgresql_database import get_database
from StudentWallet.tools.agent_tool import agent_tool
from StudentWallet.common.enum import validate_expense_category


def _bank_from_runtime(runtime: ToolRuntime[Context]) -> SimulatedBank:
    """Resolve the shared PostgreSQL pool from trusted runtime context."""
    db = get_database(runtime.context.settings)
    return SimulatedBank(db)


@agent_tool(ToolKind.WRITE, confirm=True)
def add_expense(
    amount: float,
    category: str,
    description: str = "",
    occurred_on: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Record a one-time expense and deduct it from the student's account balance.

    Args:
        amount: Positive expense amount in the account's currency.
        category: Must be one of: housing, food, transport, utilities, subscriptions, books, education, health, entertainment, clothing, other.
        description: Optional short note describing the purchase.
        occurred_on: Optional ISO date (YYYY-MM-DD); defaults to today.
    """
    # Check if category matches specified ones
    clean_category = validate_expense_category(category)

    bank = _bank_from_runtime(runtime)
    result = bank.add_expense(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        amount=amount,
        category=clean_category,
        description=description,
        occurred_on=occurred_on,
    )
    return json.dumps(result)


@agent_tool(ToolKind.WRITE, confirm=True)
def add_recurring_expense(
    name: str,
    amount: float,
    category: str,
    billing_day: int,
    frequency: str = "monthly",
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Create a new recurring expense such as rent, transit pass, or a subscription.

    Args:
        name: Descriptive name of the recurring bill (e.g. 'Gym Membership').
        amount: Positive charge amount per billing cycle.
        category: Must be one of: housing, food, transport, utilities, subscriptions, books, education, health, entertainment, clothing, other.
        billing_day: Day of the month the expense is charged (1 to 31).
        frequency: Billing cadence: 'weekly', 'monthly', or 'yearly' (default 'monthly').
    """
    # Check if category matches specified ones
    clean_category = validate_expense_category(category)

    bank = _bank_from_runtime(runtime)
    result = bank.add_recurring_expense(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        name=name,
        amount=amount,
        category=clean_category,
        billing_day=billing_day,
        frequency=frequency,
    )
    return json.dumps(result)


@agent_tool(ToolKind.WRITE, confirm=True)
def remove_recurring_expense(
    recurring_id: Optional[int] = None,
    name: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Deactivate an existing recurring expense by its numeric ID or exact name.

    Args:
        recurring_id: Optional numeric ID of the recurring expense to remove.
        name: Optional exact name of the recurring expense (case-insensitive) if ID is unknown.
    """
    bank = _bank_from_runtime(runtime)
    result = bank.remove_recurring_expense(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        recurring_id=recurring_id,
        name=name,
    )
    return json.dumps(result)