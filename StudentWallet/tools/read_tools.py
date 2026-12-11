from __future__ import annotations

import json
from typing import Optional

from langgraph.prebuilt import ToolRuntime

from StudentWallet.common.config import Context
from StudentWallet.common.enum import ToolKind
from StudentWallet.expansions.bank_simulation import SimulatedBank
from StudentWallet.expansions.postgresql_database import get_database
from StudentWallet.tools.agent_tool import agent_tool


def _bank_from_runtime(runtime: ToolRuntime[Context]) -> SimulatedBank:
    """Resolve the shared PostgreSQL pool from trusted runtime context."""
    db = get_database(runtime.context.settings)
    return SimulatedBank(db)


@agent_tool(ToolKind.READ)
def retrieve_account_balance(runtime: ToolRuntime[Context]) -> str:
    """Retrieve the current balance and currency for the student's bank account."""
    bank = _bank_from_runtime(runtime)
    result = bank.get_account_balance(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
    )
    return json.dumps(result)


@agent_tool(ToolKind.READ)
def retrieve_income(
    days: int = 30,
    limit: int = 20,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Retrieve recent income transactions and total income over the given lookback window.

    Args:
        days: Number of past days to include (default 30).
        limit: Maximum number of income entries to return (default 20).
    """
    bank = _bank_from_runtime(runtime)
    result = bank.get_income(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
        days=days,
        limit=limit,
    )
    return json.dumps(result)


@agent_tool(ToolKind.READ)
def retrieve_recurring_expenses(runtime: ToolRuntime[Context]) -> str:
    """List all active recurring expenses and their combined monthly total."""
    bank = _bank_from_runtime(runtime)
    result = bank.get_recurring_expenses(
        student_id=runtime.context.student_id,
        account_id=runtime.context.account_id,
    )
    return json.dumps(result)