"""StudentWallet tool registry."""

from StudentWallet.tools.planning_tools import (
    calculate_daily_spending_limit,
    calculate_emergency_buffer,
    compare_monthly_spending,
    find_subscription_savings,
    forecast_end_of_month_balance,
    predict_overspending,
    recommend_budget_adjustments,
    simulate_budget_scenario,
)
from StudentWallet.tools.read_tools import (
    retrieve_account_balance,
    retrieve_budget_status,
    retrieve_expenses,
    retrieve_income,
    retrieve_recurring_expenses,
    retrieve_spending_by_category,
    retrieve_todays_expenses,
    retrieve_transaction_details,
    retrieve_weeks_expenses,
)
from StudentWallet.tools.write_tools import (
    add_expense,
    add_recurring_expense,
    create_savings_goal,
    mark_transaction_reviewed,
    modify_expense,
    modify_recurring_expense,
    remove_expense,
    remove_recurring_expense,
    set_budget,
)

ALL_TOOLS = [
    # 6.1 Core read tools (ToolKind.READ)
    retrieve_account_balance,
    retrieve_todays_expenses,
    retrieve_weeks_expenses,
    retrieve_expenses,
    retrieve_income,
    retrieve_recurring_expenses,
    retrieve_budget_status,
    retrieve_spending_by_category,
    retrieve_transaction_details,
    # 6.2 Planning and calculation tools (ToolKind.PLAN)
    calculate_daily_spending_limit,
    forecast_end_of_month_balance,
    predict_overspending,
    recommend_budget_adjustments,
    simulate_budget_scenario,
    compare_monthly_spending,
    find_subscription_savings,
    calculate_emergency_buffer,
    # 6.3 Write tools (ToolKind.WRITE)
    add_expense,
    modify_expense,
    remove_expense,
    add_recurring_expense,
    modify_recurring_expense,
    remove_recurring_expense,
    set_budget,
    mark_transaction_reviewed,
    create_savings_goal,
]