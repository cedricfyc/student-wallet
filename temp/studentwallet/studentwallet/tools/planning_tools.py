"""PLANNING and CALCULATION tools (cost: 3 credits each).

IMPORTANT DESIGN RULE: the LLM never does arithmetic. Every number comes from
code (a finance service, SQL, a forecasting routine) and the model only
explains it. That is why these are tools and not prompts.

Each stub's docstring names the "calculation owner" from the project spec.
All bodies are placeholders for you to implement.
"""

from __future__ import annotations

from typing import Optional

from studentwallet.tools.registry import ToolKind, tool


@tool(kind=ToolKind.PLAN)
def calculate_daily_spending_limit(account_id: int, as_of: Optional[str] = None) -> dict:
    """Calculate how much the student can safely spend per day until the next income.

    Owner: finance service. Should subtract upcoming recurring bills and the
    emergency buffer before dividing by the remaining days.

    Args:
        account_id: The account to analyse.
        as_of: ISO 8601 timestamp; defaults to now.

    Returns:
        {"daily_limit": float, "days_remaining": int, "assumptions": [...]}
        wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: calculate_daily_spending_limit")


@tool(kind=ToolKind.PLAN)
def forecast_end_of_month_balance(account_id: int, as_of: Optional[str] = None) -> dict:
    """Forecast the account balance at the end of the current month.

    Owner: forecast service.

    Args:
        account_id: The account to analyse.
        as_of: ISO 8601 timestamp; defaults to now.

    Returns:
        {"forecast_balance": float, "low": float, "high": float} wrapped with
        build_money_result().
    """
    raise NotImplementedError("TODO: forecast_end_of_month_balance")


@tool(kind=ToolKind.PLAN)
def predict_overspending(account_id: int, period: Optional[str] = None) -> dict:
    """Detect categories that are likely to exceed their budget this month.

    Owner: forecast service.

    Args:
        account_id: The account to analyse.
        period: Month as YYYY-MM. Defaults to the current month.

    Returns:
        {"at_risk": [{"category", "projected_spend", "budget", "overage"}, ...]}
        wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: predict_overspending")


@tool(kind=ToolKind.PLAN)
def recommend_budget_adjustments(account_id: int, period: Optional[str] = None) -> dict:
    """Suggest category-level budget changes based on past spending.

    Owner: rules / optimizer. Only SUGGESTS; applying a change is a separate
    call to set_budget, which needs user confirmation.

    Args:
        account_id: The account to analyse.
        period: Month as YYYY-MM. Defaults to the current month.

    Returns:
        {"suggestions": [{"category", "current_budget", "suggested_budget", "reason"}, ...]}
        wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: recommend_budget_adjustments")


@tool(kind=ToolKind.PLAN)
def simulate_budget_scenario(
    account_id: int,
    changes: dict,
    period: Optional[str] = None,
) -> dict:
    """Simulate a what-if scenario (e.g. cut Food by 50 EUR) WITHOUT saving anything.

    Owner: scenario service.

    Args:
        account_id: The account to analyse.
        changes: Hypothetical category budget changes, e.g. {"Food": -50, "Fun": -20}
            (negative = reduce, positive = increase, in the account currency).
        period: Month as YYYY-MM. Defaults to the current month.

    Returns:
        {"baseline": {...}, "scenario": {...}, "difference": {...}} wrapped
        with build_money_result().
    """
    raise NotImplementedError("TODO: simulate_budget_scenario")


@tool(kind=ToolKind.PLAN)
def compare_monthly_spending(
    account_id: int,
    current_period: Optional[str] = None,
    previous_period: Optional[str] = None,
) -> dict:
    """Compare spending of two months, per category.

    Owner: SQL / domain service.

    Args:
        account_id: The account to analyse.
        current_period: Month as YYYY-MM. Defaults to the current month.
        previous_period: Month as YYYY-MM. Defaults to the month before current_period.

    Returns:
        {"categories": [{"category", "current", "previous", "change_percent"}, ...]}
        wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: compare_monthly_spending")


@tool(kind=ToolKind.PLAN)
def find_subscription_savings(account_id: int) -> dict:
    """Find subscriptions that could be cancelled or are duplicated.

    Owner: rules + confirmation. Only reports candidates; cancelling one is a
    separate, confirmed call to remove_recurring_expense.

    Args:
        account_id: The account to analyse.

    Returns:
        {"candidates": [{"recurring_id", "name", "monthly_cost", "reason"}, ...],
        "potential_monthly_saving": float} wrapped with build_money_result().
    """
    raise NotImplementedError("TODO: find_subscription_savings")


@tool(kind=ToolKind.PLAN)
def calculate_emergency_buffer(account_id: int, as_of: Optional[str] = None) -> dict:
    """Estimate for how many days the balance would cover essential expenses.

    Owner: finance service.

    Args:
        account_id: The account to analyse.
        as_of: ISO 8601 timestamp; defaults to now.

    Returns:
        {"days_covered": float, "daily_essential_cost": float} wrapped with
        build_money_result().
    """
    raise NotImplementedError("TODO: calculate_emergency_buffer")
