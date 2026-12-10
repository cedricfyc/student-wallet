"""
StudentWallet finance tools backed by the PostgreSQL SimulatedBank facade.
"""
from StudentWallet.tools.read_tools import (
    retrieve_account_balance,
    retrieve_income,
    retrieve_recurring_expenses,
)

from StudentWallet.tools.write_tools import (
    add_expense,
    add_recurring_expense,
    remove_recurring_expense,
)

ALL_TOOLS = [
    retrieve_account_balance,
    retrieve_income,
    retrieve_recurring_expenses,
    add_expense,
    add_recurring_expense,
    remove_recurring_expense,
]