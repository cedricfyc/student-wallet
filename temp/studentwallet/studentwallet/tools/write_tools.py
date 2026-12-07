"""WRITE tools (cost: 5 credits each, max 3 per user query by default).

These change the database, so extra safety applies:

* Tools marked `requires_confirmation=True` pause the agent: the CLI shows the
  exact call and the human must type "y" before it runs (see graph.py).
* The agent budget caps how many writes one user query may trigger.
* Inside each implementation you must still:
    - validate every input (date, amount > 0, ISO 4217 currency, ...);
    - NEVER hard-delete; "remove" means soft-delete (set deleted_at / status);
    - write an `audit_log` row with the old and new values (see db/schema.sql);
    - return the affected record id so the model can mention it.

All bodies are placeholders for you to implement.
"""

from __future__ import annotations

from typing import Optional

from studentwallet.tools.registry import ToolKind, tool


@tool(kind=ToolKind.WRITE)
def add_expense(
    account_id: int,
    amount: float,
    category: str,
    merchant: str,
    date: Optional[str] = None,
    currency: str = "EUR",
    description: Optional[str] = None,
) -> dict:
    """Record a new manual expense.

    Safety: validate date, amount (> 0) and currency.

    Args:
        account_id: The account that paid.
        amount: Positive amount in `currency` (e.g. 12.50).
        category: Category name (e.g. "Food", "Rent", "Transport").
        merchant: Where the money was spent.
        date: ISO 8601 date or timestamp of the purchase. Defaults to now.
        currency: ISO 4217 code, default EUR.
        description: Optional free-text note.

    Returns:
        {"transaction_id": int, ...} of the created record.
    """
    raise NotImplementedError("TODO: add_expense")


@tool(kind=ToolKind.WRITE, requires_confirmation=True)
def modify_expense(
    transaction_id: int,
    amount: Optional[float] = None,
    category: Optional[str] = None,
    merchant: Optional[str] = None,
    date: Optional[str] = None,
    description: Optional[str] = None,
) -> dict:
    """Correct an existing expense. Only the fields you pass are changed.

    Safety: the target transaction id is confirmed by the user; audit old/new values.

    Args:
        transaction_id: The expense to correct.
        amount: New positive amount.
        category: New category name.
        merchant: New merchant name.
        date: New ISO 8601 date or timestamp.
        description: New free-text note.

    Returns:
        {"transaction_id": int, "old": {...}, "new": {...}}
    """
    raise NotImplementedError("TODO: modify_expense")


@tool(kind=ToolKind.WRITE, requires_confirmation=True)
def remove_expense(transaction_id: int, reason: Optional[str] = None) -> dict:
    """Remove an incorrect expense (soft delete: the row is kept but hidden).

    Safety: requires user confirmation; never hard-delete.

    Args:
        transaction_id: The expense to remove.
        reason: Why it is being removed (stored in the audit log).

    Returns:
        {"transaction_id": int, "status": "voided"}
    """
    raise NotImplementedError("TODO: remove_expense")


@tool(kind=ToolKind.WRITE)
def add_recurring_expense(
    account_id: int,
    name: str,
    amount: float,
    category: str,
    frequency: str,
    next_due_date: str,
    currency: str = "EUR",
) -> dict:
    """Add a recurring bill or subscription (rent, Netflix, gym, ...).

    Safety: validate the schedule (frequency and a future-or-today due date).

    Args:
        account_id: The account that pays it.
        name: Name of the bill, e.g. "Spotify".
        amount: Positive amount per payment.
        category: Category name.
        frequency: One of "weekly", "monthly", "quarterly", "yearly".
        next_due_date: Date (YYYY-MM-DD) of the next payment.
        currency: ISO 4217 code, default EUR.

    Returns:
        {"recurring_id": int, ...} of the created record.
    """
    raise NotImplementedError("TODO: add_recurring_expense")


@tool(kind=ToolKind.WRITE)
def modify_recurring_expense(
    recurring_id: int,
    amount: Optional[float] = None,
    category: Optional[str] = None,
    frequency: Optional[str] = None,
    next_due_date: Optional[str] = None,
) -> dict:
    """Change the amount, category, frequency or due date of a recurring bill.

    Safety: audit the old and new values.

    Args:
        recurring_id: The recurring bill to change.
        amount: New positive amount per payment.
        category: New category name.
        frequency: New frequency ("weekly", "monthly", "quarterly", "yearly").
        next_due_date: New next payment date (YYYY-MM-DD).

    Returns:
        {"recurring_id": int, "old": {...}, "new": {...}}
    """
    raise NotImplementedError("TODO: modify_recurring_expense")


@tool(kind=ToolKind.WRITE, requires_confirmation=True)
def remove_recurring_expense(recurring_id: int) -> dict:
    """Stop tracking a recurring bill (status becomes "cancelled", history is kept).

    Safety: requires user confirmation; past payments must be preserved.

    Args:
        recurring_id: The recurring bill to stop tracking.

    Returns:
        {"recurring_id": int, "status": "cancelled"}
    """
    raise NotImplementedError("TODO: remove_recurring_expense")


@tool(kind=ToolKind.WRITE, requires_confirmation=True)
def set_budget(
    account_id: int,
    category: str,
    period: str,
    amount: float,
    currency: str = "EUR",
) -> dict:
    """Set (or replace) the budget of one category for one month.

    Safety: requires user confirmation.

    Args:
        account_id: The account the budget belongs to.
        category: Category name.
        period: Month as YYYY-MM.
        amount: Budget amount (>= 0) for that month.
        currency: ISO 4217 code, default EUR.

    Returns:
        {"category": str, "period": str, "old_amount": float|None, "new_amount": float}
    """
    raise NotImplementedError("TODO: set_budget")


@tool(kind=ToolKind.WRITE)
def mark_transaction_reviewed(transaction_id: int, category: Optional[str] = None) -> dict:
    """Confirm that a transaction and its category are correct.

    Safety: writes an audit event.

    Args:
        transaction_id: The transaction that was checked.
        category: If given, the category is corrected to this value first.

    Returns:
        {"transaction_id": int, "reviewed": True}
    """
    raise NotImplementedError("TODO: mark_transaction_reviewed")


@tool(kind=ToolKind.WRITE)
def create_savings_goal(
    account_id: int,
    name: str,
    target_amount: float,
    target_date: str,
    currency: str = "EUR",
) -> dict:
    """Create a savings goal with a target amount and date.

    Safety: validate that the target is positive and the date is in the future.

    Args:
        account_id: The account the goal belongs to.
        name: Name of the goal, e.g. "Laptop".
        target_amount: Positive amount to save.
        target_date: Date (YYYY-MM-DD) by which to reach it.
        currency: ISO 4217 code, default EUR.

    Returns:
        {"goal_id": int, "monthly_saving_needed": float}
    """
    raise NotImplementedError("TODO: create_savings_goal")
