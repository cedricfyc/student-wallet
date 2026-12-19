from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langgraph.prebuilt import ToolRuntime

from StudentWallet.common.config import Context
from StudentWallet.common.enum import ToolKind, validate_expense_category
from StudentWallet.expansions.finance_services import ForecastService
from StudentWallet.tools._common import (
    attach_monetary_metadata,
    bank_from_runtime,
    resolve_timezone,
    validate_iso_date,
    validate_period,
)
from StudentWallet.tools.agent_tool import agent_tool


@agent_tool(ToolKind.READ)
def retrieve_account_balance(
    as_of: Optional[str] = None,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Retrieve the current tracked balance and currency for the student's account.

    Args:
        as_of: Optional ISO date or timestamp (YYYY-MM-DD) for historical balance; defaults to now.
        timezone: Optional IANA timezone (defaults to configured Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    bank = bank_from_runtime(runtime)
    result = bank.get_account_balance(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        as_of=as_of,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.READ)
def retrieve_todays_expenses(
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Retrieve all expenses recorded for the current local calendar day.

    Args:
        timezone: Optional IANA timezone used to resolve today (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    bank = bank_from_runtime(runtime)
    result = bank.get_todays_expenses(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.READ)
def retrieve_weeks_expenses(
    week_start: Optional[str] = None,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Retrieve all expenses for a 7-day calendar week starting at week_start.

    Args:
        week_start: Optional ISO start date (YYYY-MM-DD); defaults to current week's Monday.
        timezone: Optional IANA timezone for week boundaries (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    clean_start = validate_iso_date(week_start, "week_start")
    bank = bank_from_runtime(runtime)
    result = bank.get_weeks_expenses(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        week_start=clean_start,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.READ)
def retrieve_expenses(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    category: Optional[str] = None,
    merchant: Optional[str] = None,
    sort_by: str = "date",
    limit: int = 50,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """List single expenses with their transaction ids, filtered by date range, category, and merchant.

    Args:
        date_from: Optional inclusive start date (YYYY-MM-DD).
        date_to: Optional inclusive end date (YYYY-MM-DD).
        category: Optional category from: housing, food, transport, utilities, subscriptions, books, education, health, entertainment, clothing, other.
        merchant: Optional case-insensitive merchant or description search term.
        sort_by: 'date' for newest first (default) or 'amount' for largest first.
        limit: Max number of transactions to return (default 50).
        timezone: Optional IANA timezone for timestamps (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    clean_from = validate_iso_date(date_from, "date_from")
    clean_to = validate_iso_date(date_to, "date_to")
    clean_cat = validate_expense_category(category) if category is not None else None
    bank = bank_from_runtime(runtime)
    result = bank.get_expenses(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        date_from=clean_from,
        date_to=clean_to,
        category=clean_cat,
        merchant=merchant,
        limit=limit,
        sort_by=sort_by.strip().lower(),
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.READ)
def retrieve_income(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_expected: bool = True,
    limit: int = 20,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Retrieve recorded income and expected upcoming deposits for a date range.

    Args:
        date_from: Optional inclusive start date (YYYY-MM-DD); defaults to 30 days ago.
        date_to: Optional inclusive end date (YYYY-MM-DD); defaults to today.
        include_expected: Include expected recurring/scheduled deposits (default True).
        limit: Max number of recorded income rows (default 20).
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    clean_from = validate_iso_date(date_from, "date_from")
    clean_to = validate_iso_date(date_to, "date_to")
    bank = bank_from_runtime(runtime)
    result = bank.get_income(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        date_from=clean_from,
        date_to=clean_to,
        include_expected=include_expected,
        limit=limit,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.READ)
def retrieve_recurring_expenses(
    status: str = "active",
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """List known recurring subscriptions and bills filtered by status.

    Args:
        status: Filter status: 'active', 'inactive', or 'all' (default 'active').
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    bank = bank_from_runtime(runtime)
    result = bank.get_recurring_expenses(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        status=status,
    )
    return json.dumps(
        attach_monetary_metadata(
            result,
            runtime=runtime,
            timezone=tz,
            period={"status": status},
        )
    )


@agent_tool(ToolKind.READ)
def retrieve_budget_status(
    period: Optional[str] = None,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Compare budget targets versus actual spending for a monthly period.

    Args:
        period: Optional month in 'YYYY-MM' format; defaults to current month.
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    clean_period = validate_period(period)
    bank = bank_from_runtime(runtime)
    result = bank.get_budget_status(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        period=clean_period,
        timezone=tz,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.READ)
def retrieve_spending_by_category(
    date_from: str,
    date_to: str,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Aggregate total expenses grouped by category over a date range; within one month also shows each budget.

    Args:
        date_from: Inclusive start date (YYYY-MM-DD).
        date_to: Inclusive end date (YYYY-MM-DD).
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    clean_from = validate_iso_date(date_from, "date_from")
    clean_to = validate_iso_date(date_to, "date_to")
    bank = bank_from_runtime(runtime)
    result = bank.get_spending_by_category(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        date_from=clean_from,
        date_to=clean_to,
    )
    if clean_from[:7] == clean_to[:7]:
        status = bank.get_budget_status(
            student_id=runtime.context.student_id,
            account_id=runtime.context.account_id,
            period=clean_from[:7],
            timezone=tz,
        )
        result["month_budgets"] = [
            {
                "category": row["category"],
                "budget": row["budgeted"],
                "spent_this_month": row["actual"],
                "over_budget": row["over_budget"],
            }
            for row in status["categories"]
            if row["budgeted"] > 0
        ]
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.READ)
def retrieve_transaction_details(
    transaction_id: int,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Inspect full details and audit metadata of a single transaction by ID.

    Args:
        transaction_id: Numeric ID of the transaction.
        timezone: Optional IANA timezone (defaults to Europe/Berlin).
    """
    tz = resolve_timezone(timezone, runtime)
    bank = bank_from_runtime(runtime)
    result = bank.get_transaction_details(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        transaction_id=transaction_id,
    )
    return json.dumps(attach_monetary_metadata(result, runtime=runtime, timezone=tz))


@agent_tool(ToolKind.READ)
def retrieve_financial_snapshot(
    period: Optional[str] = None,
    timezone: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Retrieve an overview of current balance, monthly cash flow, recurring baseline, and remaining daily allowance, and month-end forecast.

    Args:
        period: Optional month in 'YYYY-MM' format; defaults to current month.
        timezone: Optional IANA timezone (defaults to configured Europe/Berlin).
    """

    tz_name = (timezone or runtime.context.settings.timezone or "Europe/Berlin").strip()
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unrecognized IANA timezone: {tz_name!r}") from exc

    clean_period = None
    if period is not None:
        clean_period = period.strip()
        _PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
        if not _PERIOD_RE.fullmatch(clean_period):
            raise ValueError(f"period must be YYYY-MM, got {period!r}.")

    bank = bank_from_runtime(runtime)
    result = bank.get_financial_snapshot(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        period=clean_period,
        timezone=tz_name,
    )
    # Same numbers as the planning tools. Forecasts exist for the current month only.
    if result["period"]["month"] == datetime.now(ZoneInfo(tz_name)).strftime("%Y-%m"):
        forecast = ForecastService(bank).forecast_end_of_month_balance(
            runtime.context.student_id, runtime.context.account_id, timezone=tz_name
        )
        result["month_outlook"]["forecast_end_of_month_balance"] = forecast[
            "projected_end_of_month_balance"
        ]
    return json.dumps(result)