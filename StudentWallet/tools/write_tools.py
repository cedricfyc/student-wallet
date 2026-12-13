from __future__ import annotations

import json
from typing import Optional

from langgraph.prebuilt import ToolRuntime

from StudentWallet.common.config import Context
from StudentWallet.common.enum import ToolKind, validate_expense_category
from StudentWallet.tools._common import (
    bank_from_runtime,
    resolve_timezone,
    validate_currency,
    validate_iso_date,
    validate_period,
)
from StudentWallet.tools.agent_tool import agent_tool


@agent_tool(ToolKind.WRITE, confirm=True)
def add_expense(
    amount: float,
    category: str,
    currency: Optional[str] = None,
    merchant: str = "",
    description: str = "",
    occurred_on: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Record a manual expense in StudentWallet without initiating any bank payment or money transfer.

    Args:
        amount: Positive expense amount.
        category: Must be one of: housing, food, transport, utilities, subscriptions, books, education, health, entertainment, clothing, other.
        currency: Optional ISO-4217 currency code (defaults to account currency EUR).
        merchant: Optional merchant or store name.
        description: Optional short note describing the purchase.
        occurred_on: Optional ISO date (YYYY-MM-DD); defaults to today.
    """
    if amount <= 0:
        raise ValueError("Expense amount must be greater than 0.")
    clean_cat = validate_expense_category(category)
    clean_currency = validate_currency(currency, runtime)
    clean_date = validate_iso_date(occurred_on, "occurred_on")

    bank = bank_from_runtime(runtime)
    result = bank.add_expense(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        amount=amount,
        category=clean_cat,
        currency=clean_currency,
        merchant=merchant,
        description=description,
        occurred_on=clean_date,
    )
    return json.dumps(result)


@agent_tool(ToolKind.WRITE, confirm=True)
def modify_expense(
    transaction_id: int,
    amount: Optional[float] = None,
    category: Optional[str] = None,
    merchant: Optional[str] = None,
    description: Optional[str] = None,
    occurred_on: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Correct fields of an existing expense transaction after confirming target transaction_id.

    Args:
        transaction_id: Numeric ID of the expense transaction to modify.
        amount: Optional corrected positive amount.
        category: Optional corrected category from valid expense categories.
        merchant: Optional corrected merchant name.
        description: Optional corrected short description.
        occurred_on: Optional corrected ISO date (YYYY-MM-DD).
    """
    if amount is not None and amount <= 0:
        raise ValueError("Expense amount must be greater than 0.")
    clean_cat = validate_expense_category(category) if category is not None else None
    clean_date = validate_iso_date(occurred_on, "occurred_on")

    bank = bank_from_runtime(runtime)
    result = bank.modify_expense(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        transaction_id=transaction_id,
        amount=amount,
        category=clean_cat,
        merchant=merchant,
        description=description,
        occurred_on=clean_date,
    )
    return json.dumps(result)


@agent_tool(ToolKind.WRITE, confirm=True)
def remove_expense(
    transaction_id: int,
    reason: str = "",
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Soft-delete (void) an incorrect recorded expense entry while preserving audit history.

    Args:
        transaction_id: Numeric ID of the expense transaction to void.
        reason: Optional short reason for voiding.
    """
    bank = bank_from_runtime(runtime)
    result = bank.remove_expense(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        transaction_id=transaction_id,
        reason=reason,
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
    """Add a recurring bill or subscription with validated billing schedule.

    Args:
        name: Descriptive name (e.g. 'Gym Membership').
        amount: Positive charge amount per cycle.
        category: Must be one of: housing, food, transport, utilities, subscriptions, books, education, health, entertainment, clothing, other.
        billing_day: Day of month charged (1 to 31).
        frequency: Cadence: 'weekly', 'monthly', or 'yearly' (default 'monthly').
    """
    clean_cat = validate_expense_category(category)
    bank = bank_from_runtime(runtime)
    result = bank.add_recurring_expense(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        name=name,
        amount=amount,
        category=clean_cat,
        billing_day=billing_day,
        frequency=frequency,
    )
    return json.dumps(result)


@agent_tool(ToolKind.WRITE, confirm=True)
def modify_recurring_expense(
    recurring_id: int,
    name: Optional[str] = None,
    amount: Optional[float] = None,
    category: Optional[str] = None,
    billing_day: Optional[int] = None,
    frequency: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Update amount, billing day, frequency, name, or category of a recurring expense with audit logging.

    Args:
        recurring_id: Numeric ID of the recurring expense to modify.
        name: Optional updated name.
        amount: Optional updated positive amount.
        category: Optional updated category from valid expense categories.
        billing_day: Optional updated billing day (1 to 31).
        frequency: Optional updated cadence: 'weekly', 'monthly', or 'yearly'.
    """
    if amount is not None and amount <= 0:
        raise ValueError("Recurring expense amount must be greater than 0.")
    if billing_day is not None and not 1 <= billing_day <= 31:
        raise ValueError("billing_day must be between 1 and 31.")
    clean_freq = None
    if frequency is not None:
        clean_freq = frequency.strip().lower()
        if clean_freq not in ("weekly", "monthly", "yearly"):
            raise ValueError("frequency must be 'weekly', 'monthly', or 'yearly'.")
    clean_cat = validate_expense_category(category) if category is not None else None

    bank = bank_from_runtime(runtime)
    result = bank.modify_recurring_expense(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        recurring_id=recurring_id,
        name=name,
        amount=amount,
        category=clean_cat,
        billing_day=billing_day,
        frequency=clean_freq,
    )
    return json.dumps(result)


@agent_tool(ToolKind.WRITE, confirm=True)
def remove_recurring_expense(
    recurring_id: Optional[int] = None,
    name: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Stop tracking an active recurring expense while preserving historical records.

    Args:
        recurring_id: Optional numeric ID of the recurring expense.
        name: Optional exact name (case-insensitive) if ID is unknown.
    """
    bank = bank_from_runtime(runtime)
    result = bank.remove_recurring_expense(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        recurring_id=recurring_id,
        name=name,
    )
    return json.dumps(result)


@agent_tool(ToolKind.WRITE, confirm=True)
def set_budget(
    category: str,
    amount: float,
    period: Optional[str] = None,
    currency: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Set or update a category spending budget for a month.

    Args:
        category: Must be one of: housing, food, transport, utilities, subscriptions, books, education, health, entertainment, clothing, other.
        amount: Positive monthly budget limit.
        period: Optional month in 'YYYY-MM' format; defaults to current month.
        currency: Optional ISO-4217 currency code (defaults to EUR).
    """
    if amount <= 0:
        raise ValueError("Budget amount must be greater than 0.")
    clean_cat = validate_expense_category(category)
    clean_period = validate_period(period)
    clean_currency = validate_currency(currency, runtime)
    tz = resolve_timezone(None, runtime)

    bank = bank_from_runtime(runtime)
    result = bank.set_budget(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        category=clean_cat,
        amount=amount,
        period=clean_period,
        currency=clean_currency,
        timezone=tz,
    )
    return json.dumps(result)


@agent_tool(ToolKind.WRITE, confirm=False)
def mark_transaction_reviewed(
    transaction_id: int,
    category: Optional[str] = None,
    note: str = "",
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Confirm a transaction's categorization and log a review audit event.

    Args:
        transaction_id: Numeric ID of the transaction to mark reviewed.
        category: Optional confirmed or corrected category from valid expense categories.
        note: Optional short audit note.
    """
    clean_cat = validate_expense_category(category) if category is not None else None
    bank = bank_from_runtime(runtime)
    result = bank.mark_transaction_reviewed(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        transaction_id=transaction_id,
        category=clean_cat,
        note=note,
    )
    return json.dumps(result)


@agent_tool(ToolKind.WRITE, confirm=True)
def create_savings_goal(
    name: str,
    target_amount: float,
    target_date: str,
    currency: Optional[str] = None,
    initial_amount: float = 0.0,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Create a savings target with validated target amount and future deadline date.

    Args:
        name: Short name for the savings goal.
        target_amount: Positive target savings amount.
        target_date: Future deadline date in ISO format (YYYY-MM-DD).
        currency: Optional ISO-4217 currency code (defaults to EUR).
        initial_amount: Optional starting amount already saved (default 0.0).
    """
    clean_date = validate_iso_date(target_date, "target_date")
    clean_currency = validate_currency(currency, runtime)
    tz = resolve_timezone(None, runtime)

    bank = bank_from_runtime(runtime)
    result = bank.create_savings_goal(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        name=name,
        target_amount=target_amount,
        target_date=clean_date,
        currency=clean_currency,
        initial_amount=initial_amount,
        timezone=tz,
    )
    return json.dumps(result)