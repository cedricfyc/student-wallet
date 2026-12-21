# StudentWallet benchmark (all 33 tools)

2026-12-20T21:52:32+01:00 · model: qwen at http://127.0.0.1:8080/v1

| Measure | Result |
|---|---|
| Correct | 52 of 66 (78.8%) |
| **Cost per correct answer** | **0.000327 EUR** |
| Total cost | 0.017028 EUR |
| Average cost per task | 0.000258 EUR |
| Tokens per correct answer | 18645 |
| Time per task, median / p95 | 33.9 s / 88.0 s |
| Model calls / tool calls per task | 2.12 / 1.12 |
| Valid tool calls | 95.9% |
| Stopped by a limit | 0.0% |
| Correct: read | 19/20 |
| Correct: planning | 13/16 |
| Correct: write | 20/30 |

Cost basis: ESTIMATED electricity, not measured: time x 65 W x 0.35 per kWh. Hardware cost is not included.

## Result per tool

"Used" means the AI chose the tool this task was written for. "Correct" only looks at the result, so another fitting tool also counts.

| Tool | Type | Correct | Used | Median seconds | Tokens per task |
|---|---|---|---|---|---|
| `retrieve_account_balance` | read | 2 of 2 | 2 of 2 | 20.2 | 13640 |
| `retrieve_todays_expenses` | read | 2 of 2 | 2 of 2 | 32.7 | 13822 |
| `retrieve_weeks_expenses` | read | 1 of 2 | 2 of 2 | 31.6 | 13750 |
| `retrieve_expenses` | read | 2 of 2 | 2 of 2 | 27.2 | 13736 |
| `retrieve_income` | read | 2 of 2 | 2 of 2 | 46.6 | 13994 |
| `retrieve_recurring_expenses` | read | 2 of 2 | 2 of 2 | 42.2 | 13894 |
| `retrieve_budget_status` | read | 2 of 2 | 1 of 2 | 75.4 | 14134 |
| `retrieve_spending_by_category` | read | 2 of 2 | 2 of 2 | 51.4 | 13967 |
| `retrieve_transaction_details` | read | 2 of 2 | 2 of 2 | 49.2 | 13830 |
| `retrieve_financial_snapshot` | read | 2 of 2 | 2 of 2 | 71.9 | 14094 |
| `calculate_daily_spending_limit` | planning | 2 of 2 | 2 of 2 | 31.8 | 13732 |
| `forecast_end_of_month_balance` | planning | 2 of 2 | 2 of 2 | 28.9 | 13741 |
| `predict_overspending` | planning | 2 of 2 | 2 of 2 | 44.3 | 13836 |
| `recommend_budget_adjustments` | planning | 2 of 2 | 2 of 2 | 62.8 | 14013 |
| `simulate_budget_scenario` | planning | 0 of 2 | 2 of 2 | 48.9 | 20684 |
| `compare_monthly_spending` | planning | 1 of 2 | 2 of 2 | 52.3 | 13936 |
| `find_subscription_savings` | planning | 2 of 2 | 2 of 2 | 38.0 | 13864 |
| `calculate_emergency_buffer` | planning | 2 of 2 | 2 of 2 | 29.6 | 13720 |
| `add_expense` | write | 1 of 2 | 2 of 2 | 35.4 | 13720 |
| `modify_expense` | write | 1 of 2 | 2 of 2 | 103.4 | 22138 |
| `remove_expense` | write | 2 of 2 | 2 of 2 | 78.1 | 21806 |
| `add_recurring_expense` | write | 2 of 2 | 2 of 2 | 32.8 | 13672 |
| `modify_recurring_expense` | write | 1 of 2 | 1 of 2 | 49.3 | 20936 |
| `remove_recurring_expense` | write | 2 of 2 | 2 of 2 | 23.6 | 13570 |
| `set_budget` | write | 2 of 2 | 2 of 2 | 19.9 | 13574 |
| `mark_transaction_reviewed` | write | 1 of 2 | 2 of 2 | 26.9 | 13616 |
| `create_savings_goal` | write | 2 of 2 | 2 of 2 | 38.2 | 13727 |
| `add_income` | write | 2 of 2 | 2 of 2 | 29.0 | 13674 |
| `modify_income` | write | 0 of 2 | 2 of 2 | 24.0 | 13590 |
| `remove_income` | write | 0 of 2 | 2 of 2 | 16.8 | 13516 |
| `add_recurring_income` | write | 2 of 2 | 2 of 2 | 31.6 | 13664 |
| `modify_recurring_income` | write | 0 of 2 | 2 of 2 | 29.2 | 13612 |
| `remove_recurring_income` | write | 2 of 2 | 2 of 2 | 24.1 | 13578 |

Tools the AI never used in this run: none.

| Task | What | Correct | Seconds | Tokens | Tools used |
|---|---|---|---|---|---|
| A01 | Balance | yes | 18.48 | 13608 | retrieve_account_balance |
| A02 | Enough money | yes | 21.93 | 13671 | retrieve_account_balance |
| A03 | Today, one by one | yes | 33.75 | 13825 | retrieve_todays_expenses |
| A04 | Today in total | yes | 31.56 | 13818 | retrieve_todays_expenses |
| A05 | This week, one by one | yes | 34.15 | 13837 | retrieve_weeks_expenses |
| A06 | This week in total | **NO** | 29.01 | 13662 | retrieve_weeks_expenses |
| A07 | Find a purchase | yes | 21.98 | 13695 | retrieve_expenses |
| A08 | One shop | yes | 32.41 | 13778 | retrieve_expenses |
| A09 | One income | yes | 41.41 | 13981 | retrieve_income |
| A10 | All income | yes | 51.75 | 14006 | retrieve_income |
| A11 | All bills | yes | 57.87 | 13959 | retrieve_recurring_expenses |
| A12 | One due date | yes | 26.62 | 13829 | retrieve_recurring_expenses |
| A13 | All budgets | yes | 103.86 | 14235 | retrieve_budget_status |
| A14 | Budget left | yes | 46.85 | 14033 | retrieve_spending_by_category |
| A15 | Top category | yes | 41.84 | 14014 | retrieve_spending_by_category |
| A16 | Last month by category | yes | 61.05 | 13920 | retrieve_spending_by_category |
| A17 | One transaction | yes | 63.9 | 13886 | retrieve_transaction_details |
| A18 | Reviewed or not | yes | 34.42 | 13773 | retrieve_transaction_details |
| A19 | Overview | yes | 55.79 | 14036 | retrieve_financial_snapshot |
| A20 | Snapshot | yes | 88.05 | 14153 | retrieve_financial_snapshot |
| A21 | Safe amount per day | yes | 29.63 | 13710 | calculate_daily_spending_limit |
| A22 | Is 15 euros a day fine | yes | 34.0 | 13755 | calculate_daily_spending_limit |
| A23 | Last day of the month | yes | 29.76 | 13742 | forecast_end_of_month_balance |
| A24 | If I go on like this | yes | 28.07 | 13740 | forecast_end_of_month_balance |
| A25 | Budgets at risk | yes | 54.01 | 13896 | predict_overspending |
| A26 | One budget at risk | yes | 34.58 | 13776 | predict_overspending |
| A27 | Save 40 euros | yes | 67.01 | 14025 | recommend_budget_adjustments |
| A28 | Save 15 euros | yes | 58.68 | 14001 | recommend_budget_adjustments |
| A29 | More for transport | **NO** | 35.81 | 13762 | simulate_budget_scenario |
| A30 | Less income | **NO** | 61.92 | 27606 | simulate_budget_scenario, simulate_budget_scenario, simulate_budget_scenario |
| A31 | Both totals | yes | 72.32 | 14115 | compare_monthly_spending |
| A32 | More or less food | **NO** | 32.19 | 13756 | compare_monthly_spending |
| A33 | Cancel one | yes | 34.86 | 13844 | find_subscription_savings |
| A34 | Which one saves more | yes | 41.15 | 13885 | find_subscription_savings |
| A35 | Days covered | yes | 31.03 | 13717 | calculate_emergency_buffer |
| A36 | At least 30 days | yes | 28.23 | 13723 | calculate_emergency_buffer |
| A37 | Add a meal | yes | 29.93 | 13690 | add_expense |
| A38 | Add a haircut | **NO** | 40.84 | 13751 | add_expense |
| A39 | Correct today's bus | yes | 96.56 | 29847 | modify_expense, retrieve_expenses, modify_expense |
| A40 | Correct the ticket | **NO** | 110.22 | 14429 | modify_expense |
| A41 | Returned shoes | yes | 75.99 | 21800 | remove_expense, remove_expense |
| A42 | Paid by a friend | yes | 80.25 | 21811 | remove_expense, remove_expense |
| A43 | Add insurance | yes | 35.38 | 13676 | add_recurring_expense |
| A44 | Add a subscription | yes | 30.24 | 13668 | add_recurring_expense |
| A45 | New price | **NO** | 32.66 | 13652 | add_recurring_expense |
| A46 | New billing day | yes | 65.96 | 28221 | modify_recurring_expense, retrieve_recurring_expenses, modify_recurring_expense |
| A47 | Cancelled subscription | yes | 23.54 | 13566 | remove_recurring_expense |
| A48 | No phone contract | yes | 23.73 | 13575 | remove_recurring_expense |
| A49 | New budget | yes | 19.68 | 13571 | set_budget |
| A50 | Lower a budget | yes | 20.15 | 13576 | set_budget |
| A51 | Review by number | yes | 34.0 | 13689 | mark_transaction_reviewed |
| A52 | Review by name | **NO** | 19.71 | 13543 | mark_transaction_reviewed |
| A53 | Driving licence | yes | 38.98 | 13728 | create_savings_goal |
| A54 | Bike | yes | 37.37 | 13726 | create_savings_goal |
| A55 | Sold a bike | yes | 32.5 | 13701 | add_income |
| A56 | Birthday money | yes | 25.46 | 13646 | add_income |
| A57 | Correct the refund | **NO** | 26.86 | 13610 | modify_income |
| A58 | Correct the salary | **NO** | 21.18 | 13571 | modify_income |
| A59 | Refund by mistake | **NO** | 16.65 | 13514 | remove_income |
| A60 | Money never arrived | **NO** | 17.02 | 13519 | remove_income |
| A61 | Money from parents | yes | 30.23 | 13659 | add_recurring_income |
| A62 | Tutoring | yes | 32.96 | 13669 | add_recurring_income |
| A63 | Higher salary | **NO** | 36.0 | 13645 | modify_recurring_income |
| A64 | New pay day | **NO** | 22.5 | 13580 | modify_recurring_income |
| A65 | Job ended | yes | 22.67 | 13570 | remove_recurring_income |
| A66 | Scholarship ended | yes | 25.45 | 13585 | remove_recurring_income |

## Wrong answers

- **A06** How much money did I spend since Monday?  
  Answer: Since Monday, December 3, 2026, you have not spent any money. Your expenses for the week from December 3 to December 9, 2026, total €0.00.
- **A29** What would my month-end balance be if I spent 25 euros more on transport this month?  
  Answer: If you spend 25 euros more on transport this month, your month-end balance would be projected to be 1,494.17 EUR. This is a result of the increased spending on transport, which would reduce your balance by 25 EUR from the baseline of 1,469.17 EUR.
- **A30** What would my balance be at the end of this month if I earned 80 euros less?  
  Answer: I apologize for the confusion. The "income" category is not a valid expense category. Let me rephrase the question to use a valid expense category. Would you like to know how your balance would be at the end of this month if you earned 80 euros less in one of the valid expense categories (e.g., salary, minijob, BAföG, scholarship, family support, freelance, refund, other)?
- **A32** Did I spend more on food this month than last month? Start with yes or no, and tell me the difference in euros.  
  Answer: Yes, you spent less on food this month compared to last month. The difference is €32.60. This represents a 34.3% decrease from last month's spending.
- **A38** Please add 27.50 euros for a haircut today.  
  Answer: The 27.50 euros for the haircut has been successfully recorded as an expense under the 'entertainment' category. The transaction ID is 1759, and the new balance is 1565.80 euros. Let me know if you need any further assistance!
- **A40** I entered the wrong price for the concert ticket this month. It was 40 euros. Please change it.  
  Answer: I need to find the correct transaction ID for the concert ticket expense you mentioned. Could you please confirm which of the following expenses corresponds to the concert ticket:  1. ID 1781: 35.0 EUR for "Concert ticket" on 2026-12-01 2. ID 1780: 89.0 EUR for "Winter shoes" on 2026-12-01 3. ID 1779: 57.8 EUR for "Groceries" on 2026-12-01 4. ID 1778: 430.0 EUR for "Room rent" on 2026-12-01 5. ID 
- **A45** Disney+ now costs 10.99 per month. Please update it.  
  Answer: I have added the Disney+ subscription as a recurring expense. It is now set to cost 10.99 EUR per month, with the billing day on the 1st of each month. Let me know if you need any further adjustments!
- **A52** I checked the winter shoes expense and it is correct. Please mark it as reviewed.  
  Answer: The transaction with ID 123 was not found. Please provide the correct transaction ID for the winter shoes expense so I can mark it as reviewed.
- **A57** The electricity refund I received this month was 65 euros, not 60. Please correct it.  
  Answer: I couldn't find an income entry with the ID you provided. Could you please confirm the transaction ID of the electricity refund you want to correct?
- **A58** The cafe salary I received this month was 745 euros, not 720. Please correct that income entry only.  
  Answer: The income entry with ID 123 was not found. Please provide the correct transaction ID of the income entry you want to modify.
- **A59** I entered the electricity refund by mistake. Please delete that income.  
  Answer: The income entry with ID 123 was not found. Please provide the correct transaction ID of the income you want to delete.
- **A60** This month's scholarship payment never arrived. Please delete that income entry only.  
  Answer: The income entry with ID 123 was not found. Please provide the correct transaction ID of the scholarship payment you want to delete.
- **A63** My monthly cafe salary is now 760 euros. Please update the recurring income called Cafe.  
  Answer: The recurring income item with ID 123 could not be found. Please provide the correct ID or name of the "Cafe" income to update it. If you don't know the ID, I can help you find it by searching for the "Cafe" income. Would you like me to look it up for you?
- **A64** My scholarship is now paid on the 10th of every month. Please change the pay day of the recurring income called Scholarship.  
  Answer: The recurring income item with ID 123 was not found. Please provide the correct ID or the name of the recurring income you want to modify.

Every step of every task is in `tools.json`.
