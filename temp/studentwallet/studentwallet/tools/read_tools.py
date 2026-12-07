"""Core READ tools (cost: 1 credit each).

These only query data; they never change anything. All monetary results must
use `build_money_result()` from tools/common.py (currency + exact period +
source timestamp).

Every function body below is intentionally a stub: implement the logic and
delete the `raise NotImplementedError` line. Keep the signatures and
docstrings in sync with what you implement - the model only sees what the
registry derives from them.
"""

from __future__ import annotations

from typing import Optional

from studentwallet.tools.registry import ToolKind, tool


@tool(kind=ToolKind.READ)
def retrieve_account_balance(account_id: int, as_of: Optional[str] = None) -> dict:
    """Get the current and available balance of an account.

    Args:
        account_id: The account to look at.
        as_of: ISO 8601 timestamp for a historical balance. Defaults to now.

    Returns:
        {"current_balance": float, "available_balance": float, ...} wrapped
        with build_money_result().
    """
    raise NotImplementedError("TODO: retrieve_account_balance")


@tool(kind=ToolKind.READ)
def retrieve_todays_expenses(account_id: int, timezone: str = "Europe/Berlin") -> dict:
    """List all expenses of today (local calendar day) and their total.

    Args:
        account_id: The account to look at.
        timezone: IANA timezone that defines where "today" starts and ends.

    Returns:
        {"total": float, "transactions": [...]} wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: retrieve_todays_expenses")


@tool(kind=ToolKind.READ)
def retrieve_weeks_expenses(
    account_id: int,
    week_start: Optional[str] = None,
    timezone: str = "Europe/Berlin",
) -> dict:
    """List the expenses of one calendar week (Monday to Sunday) and their total.

    Args:
        account_id: The account to look at.
        week_start: Date (YYYY-MM-DD) of the Monday that starts the week.
            Defaults to the current week.
        timezone: IANA timezone used to compute the week boundaries.

    Returns:
        {"total": float, "transactions": [...]} wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: retrieve_weeks_expenses")


@tool(kind=ToolKind.READ)
def retrieve_expenses(
    account_id: int,
    date_from: str,
    date_to: str,
    category: Optional[str] = None,
    merchant: Optional[str] = None,
) -> dict:
    """Search expenses between two dates, optionally filtered by category or merchant.

    Args:
        account_id: The account to look at.
        date_from: First day to include (YYYY-MM-DD).
        date_to: Last day to include (YYYY-MM-DD).
        category: Only this category (e.g. "Food").
        merchant: Only merchants whose name contains this text.

    Returns:
        {"total": float, "transactions": [...]} wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: retrieve_expenses")


@tool(kind=ToolKind.READ)
def retrieve_income(account_id: int, date_from: str, date_to: str) -> dict:
    """List income received and expected deposits between two dates.

    Args:
        account_id: The account to look at.
        date_from: First day to include (YYYY-MM-DD).
        date_to: Last day to include (YYYY-MM-DD).

    Returns:
        {"received_total": float, "expected_total": float, "items": [...]}
        wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: retrieve_income")


@tool(kind=ToolKind.READ)
def retrieve_recurring_expenses(account_id: int, status: Optional[str] = None) -> dict:
    """List known subscriptions and recurring bills.

    Args:
        account_id: The account to look at.
        status: Filter by "active", "paused" or "cancelled". Default: all.

    Returns:
        {"monthly_total": float, "items": [...]} wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: retrieve_recurring_expenses")


@tool(kind=ToolKind.READ)
def retrieve_budget_status(account_id: int, period: Optional[str] = None) -> dict:
    """Compare the budget with the actual spending for a month, per category.

    Args:
        account_id: The account to look at.
        period: Month as YYYY-MM. Defaults to the current month.

    Returns:
        {"categories": [{"category", "budget", "spent", "remaining"}, ...]}
        wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: retrieve_budget_status")


@tool(kind=ToolKind.READ)
def retrieve_spending_by_category(account_id: int, date_from: str, date_to: str) -> dict:
    """Sum up expenses per category between two dates.

    Args:
        account_id: The account to look at.
        date_from: First day to include (YYYY-MM-DD).
        date_to: Last day to include (YYYY-MM-DD).

    Returns:
        {"categories": [{"category", "total", "share_percent"}, ...]} wrapped
        with build_money_result().
    """
    raise NotImplementedError("TODO: retrieve_spending_by_category")


@tool(kind=ToolKind.READ)
def retrieve_transaction_details(transaction_id: int) -> dict:
    """Show every detail of one transaction (amount, category, merchant, review status).

    Args:
        transaction_id: The id of the transaction.

    Returns:
        The full transaction record wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: retrieve_transaction_details")
