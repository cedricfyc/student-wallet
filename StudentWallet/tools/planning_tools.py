from __future__ import annotations

import json
from typing import Optional

from langgraph.prebuilt import ToolRuntime

from StudentWallet.common.config import Context
from StudentWallet.common.enum import ToolKind, validate_expense_category
from StudentWallet.expansions.finance_services import (
    BudgetOptimizerService,
    FinanceService,
    ForecastService,
    ScenarioService,
    SubscriptionRulesService,
)
from StudentWallet.tools._common import (
    attach_monetary_metadata,
    bank_from_runtime,
    resolve_timezone,
    validate_iso_date,
    validate_period,
)
from StudentWallet.tools.agent_tool import agent_tool


@agent_tool(ToolKind.PLAN)
def calculate_daily_spending_limit(
    as_of: Optional[str] = None,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Calculate safe daily discretionary spending limit for the remainder of the month.

    Args:
        as_of: Optional ISO date (YYYY-MM-DD); defaults to today.
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    clean_as_of = validate_iso_date(as_of, "as_of")
    service = FinanceService(bank_from_runtime(runtime))
    result = service.calculate_daily_spending_limit(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        as_of=clean_as_of,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.PLAN)
def forecast_end_of_month_balance(
    period: Optional[str] = None,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Forecast projected cash balance at month end using current pace and recurring items.

    Args:
        period: Optional; only the current month ('YYYY-MM') is supported.
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    clean_period = validate_period(period)
    service = ForecastService(bank_from_runtime(runtime))
    result = service.forecast_end_of_month_balance(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        period=clean_period,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.PLAN)
def predict_overspending(
    period: Optional[str] = None,
    category: Optional[str] = None,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Detect categories likely to breach their monthly budget at current spending pace.

    Args:
        period: Optional month in 'YYYY-MM' format; defaults to current month.
        category: Optional category filter from valid expense categories.
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    clean_period = validate_period(period)
    clean_cat = validate_expense_category(category) if category is not None else None
    service = ForecastService(bank_from_runtime(runtime))
    result = service.predict_overspending(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        period=clean_period,
        category=clean_cat,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.PLAN)
def recommend_budget_adjustments(
    period: Optional[str] = None,
    target_savings: Optional[float] = None,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Recommend category-level budget cuts to prevent overrun or reach a savings target.

    Args:
        period: Optional month in 'YYYY-MM' format; defaults to current month.
        target_savings: Optional additional savings goal for the month.
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    if target_savings is not None and target_savings < 0:
        raise ValueError("target_savings cannot be negative.")
    tz = resolve_timezone(timezone, runtime)
    clean_period = validate_period(period)
    service = BudgetOptimizerService(bank_from_runtime(runtime))
    result = service.recommend_budget_adjustments(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        period=clean_period,
        target_savings=target_savings,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.PLAN)
def simulate_budget_scenario(
    category_deltas: dict[str, float],
    income_delta: float = 0.0,
    period: Optional[str] = None,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Compare hypothetical category spending or income changes against current month forecast.

    Args:
        category_deltas: JSON dict of category to signed change (e.g. {"food": -40, "transport": 15}).
        income_delta: Signed monthly income adjustment (default 0.0).
        period: Optional; only the current month ('YYYY-MM') is supported.
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    clean_deltas = {
        validate_expense_category(cat): float(delta)
        for cat, delta in category_deltas.items()
    }
    tz = resolve_timezone(timezone, runtime)
    clean_period = validate_period(period)
    service = ScenarioService(bank_from_runtime(runtime))
    result = service.simulate_budget_scenario(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        category_deltas=clean_deltas,
        income_delta=income_delta,
        period=clean_period,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.PLAN)
def compare_monthly_spending(
    current_period: Optional[str] = None,
    previous_period: Optional[str] = None,
    category: Optional[str] = None,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Compare spending totals and category deltas between current and previous months.

    Args:
        current_period: Optional current month ('YYYY-MM'); defaults to this month.
        previous_period: Leave out to compare with last month; only set it ('YYYY-MM') if the user names another month.
        category: Optional category filter from valid expense categories.
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    cur_p = validate_period(current_period)
    prev_p = validate_period(previous_period)
    clean_cat = validate_expense_category(category) if category is not None else None
    bank = bank_from_runtime(runtime)
    result = bank.compare_monthly_spending(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        current_period=cur_p,
        previous_period=prev_p,
        category=clean_cat,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.PLAN)
def find_subscription_savings(
    lookback_days: int = 90,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Show each subscription with its price and what cancelling it would save per month and per year (cancels nothing).

    Args:
        lookback_days: Past days window to analyze (default 90).
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    service = SubscriptionRulesService(bank_from_runtime(runtime))
    result = service.find_subscription_savings(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        lookback_days=lookback_days,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.PLAN)
def calculate_emergency_buffer(
    essential_categories: Optional[list[str]] = None,
    lookback_days: int = 90,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Estimate how many days of essential expenses the available balance can cover.

    Args:
        essential_categories: Optional list of essential categories; defaults to housing, food, transport, utilities, health.
        lookback_days: Past days used to calculate daily essential burn rate (default 90).
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    clean_essentials = (
        [validate_expense_category(c) for c in essential_categories]
        if essential_categories is not None
        else ["housing", "food", "transport", "utilities", "health"]
    )
    tz = resolve_timezone(timezone, runtime)
    service = FinanceService(bank_from_runtime(runtime))
    result = service.calculate_emergency_buffer(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        essential_categories=clean_essentials,
        lookback_days=lookback_days,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))