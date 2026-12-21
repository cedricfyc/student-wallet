# StudentWallet Tools Architecture & Breakdown

Complete reference for all **33 tools** across `read_tools.py` (10), `write_tools.py` (15), and `planning_tools.py` (8), plus backend execution in `finance_services.py`, `bank_simulation.py`, and `postgresql_database.py`.

---

## System Architecture

1. **Tool Layer (`read_tools.py`, `write_tools.py`, `planning_tools.py`)**
   - Decorated with `@agent_tool(ToolKind.<READ|WRITE|PLAN>, confirm=...)`.
   - LangGraph injects `runtime: ToolRuntime[Context]` (`student_id`, `account_id`, `settings`, bank handle via `bank_from_runtime`).
   - Validates inputs (ISO dates, `YYYY-MM` periods, expense categories, currency codes, timezones).
   - Returns JSON strings via `json.dumps(...)`. Read and Plan tools wrap payloads in `attach_monetary_metadata(...)` (except `retrieve_financial_snapshot`); Write tools return raw bank dicts.
2. **Service Layer (`finance_services.py`)**
   - Deterministic planning math (`FinanceService`, `ForecastService`, `BudgetOptimizerService`, `ScenarioService`, `SubscriptionRulesService`).
   - Separates fixed recurring bills from variable daily spending via exact `(category, round(amount, 2))` matching (`_recurring_already_paid`).
3. **Repository Layer (`bank_simulation.py` -> `SimulatedBank`)**
   - Enforces tenant isolation on every call via `_resolve_account(student_id, account_id)`. Missing `account_id` auto-resolves or creates default `"Student Checking"` (`EUR`, `0.0`) via `init_account`.
   - Writes execute atomically inside `self._db.transaction()`, lock mutated transaction rows with `FOR UPDATE`, update `bank_accounts.balance` inline, soft-delete/deactivate records (`deleted_at` / `active = FALSE`), and log before/after JSON snapshots to `bank_audit_events` via `_audit`.
4. **Database Layer (`postgresql_database.py` -> `PostgresqlDatabase`)**
   - Wraps `psycopg_pool.ConnectionPool` (`min_size=1`, `max_size=4`, `row_factory=dict_row`), singleton-cached via `@lru_cache(maxsize=1)` in `get_database(settings)`.
   - Every `execute`, `fetch_one`, `fetch_all`, and `transaction()` runs in an explicit PostgreSQL transaction.

---

## Read Tools (`read_tools.py` — 10 Tools, `ToolKind.READ`)

| Tool | Delegate | What It Does | How It Achieves Result |
| :--- | :--- | :--- | :--- |
| `retrieve_account_balance` | `bank.get_account_balance` | Returns current or historical account balance + currency. | Reads `bank_accounts.balance`. If `as_of` provided, rewinds active `bank_transactions` where `occurred_on > as_of_date`: `balance = current_balance - inc_after + exp_after`. |
| `retrieve_todays_expenses` | `bank.get_todays_expenses` | Lists all expenses for today in local timezone. | Resolves local `today` via `ZoneInfo(timezone)`; delegates to `get_expenses(date_from=today, date_to=today, limit=200)`. |
| `retrieve_weeks_expenses` | `bank.get_weeks_expenses` | Lists 7-day expenses starting at `week_start` (defaults current Monday). | Computes `start` (validated ISO date or `today - timedelta(days=today.weekday())`) and `end = start + 6 days`; delegates to `get_expenses(..., limit=500)`. |
| `retrieve_expenses` | `bank.get_expenses` | Queries individual expense rows with filters and sorting. | Validates dates/category; queries active (`deleted_at IS NULL`) expenses with optional `date_from`, `date_to`, `LOWER(category)`, `merchant/description ILIKE`, `sort_by` (`date` or `amount`), clamped `limit` `[1, 500]`. Runs separate `COUNT`/`SUM` query for true totals; if truncated, attaches `note` and `largest_expense`. |
| `retrieve_income` | `bank.get_income` | Lists recorded income and optional expected upcoming deposits. | Queries active `tx_type='income'` rows between `date_from` (default `today - 30d`) and `date_to` (default `today`), clamped `limit` `[1, 200]`. If `include_expected=True`, fetches active `bank_expected_income` rows and sums monthly expected total. |
| `retrieve_recurring_expenses` | `bank.get_recurring_expenses` | Lists recurring bills/subscriptions by status (`active`, `inactive`, `all`). | Queries `bank_recurring_expenses` ordered by `billing_day`. Computes `monthly_total` for active items (`monthly: 1x`, `weekly: 52/12`, `yearly: 1/12`). Passes `period={"status": status}` to metadata wrapper. |
| `retrieve_budget_status` | `bank.get_budget_status` | Compares monthly budget targets vs actual spend per category. | Resolves `YYYY-MM` bounds; fetches `bank_budgets` and `SUM(amount)` grouped by `category` from `bank_transactions`. Unions category keys; computes `remaining`, `percent_used`, `over_budget`, and grand totals. |
| `retrieve_spending_by_category` | `bank.get_spending_by_category` (+ `get_budget_status`) | Aggregates expense totals, counts, and `%` share per category over a date range. | Validates `date_from <= date_to`; groups active expenses by `category` ordered by `total DESC` and computes `share_percent`. If `date_from` and `date_to` fall in same `YYYY-MM`, tool wrapper calls `get_budget_status` and appends `month_budgets` for categories with `budgeted > 0`. |
| `retrieve_transaction_details` | `bank.get_transaction_details` | Inspects full record + audit metadata of one transaction by ID. | Queries `bank_transactions` by `(id, account_id)` including voided rows (`deleted_at`, `void_reason`, `created_at`, `reviewed`). Returns `status: "not_found"` if missing. |
| `retrieve_financial_snapshot` | `bank.get_financial_snapshot` (+ `ForecastService`) | Returns comprehensive monthly overview: balance, cash flow, recurring baseline, daily allowance, top 5 categories, EOM forecast. | Queries balance, MTD income/expense sums & counts, top 5 expense categories, active `bank_recurring_income` and `bank_recurring_expenses`, monthly equivalents, and remaining scheduled items to compute `projected_discretionary_pool` and `estimated_daily_allowance`. Tool wrapper skips `attach_monetary_metadata`; if target month is current month, calls `ForecastService.forecast_end_of_month_balance` and injects `forecast_end_of_month_balance`. |

---

## Write Tools (`write_tools.py` — 15 Tools, `ToolKind.WRITE`)

All write tools require user confirmation (`confirm=True`) **except** `mark_transaction_reviewed` (`confirm=False`). None initiate real bank transfers.

### Expense Writes

| Tool | Confirm | Delegate | What It Does | How It Achieves Result |
| :--- | :--- | :--- | :--- | :--- |
| `add_expense` | `True` | `bank.add_expense` | Records manual expense and deducts from balance. | Validates `amount > 0`, category, currency match with account, ISO date (default today). Inserts `bank_transactions` (`tx_type='expense'`, `record_source='manual'`), runs `balance = balance - amount`, logs `add_manual_expense` audit event. |
| `modify_expense` | `True` | `bank.modify_expense` | Edits existing expense and adjusts balance by delta. | Requires >=1 field and `amount > 0` if set. Locks active expense row (`FOR UPDATE`). If missing, returns `status: "not_found"` + `recent_expenses` (last 10) for ID recovery. Updates row, runs `balance = balance - (new_amount - old_amount)`, logs `modify_expense`. |
| `remove_expense` | `True` | `bank.remove_expense` | Soft-deletes (voids) expense and refunds balance. | Locks active expense row (`FOR UPDATE`); returns `recent_expenses` if not found. Sets `deleted_at = now()`, `void_reason = reason`, runs `balance = balance + old_amount`, logs `soft_delete_expense`. |

### Recurring Expense Writes

| Tool | Confirm | Delegate | What It Does | How It Achieves Result |
| :--- | :--- | :--- | :--- | :--- |
| `add_recurring_expense` | `True` | `bank.add_recurring_expense` | Creates new active recurring bill/subscription. | Validates `amount > 0`, `1 <= billing_day <= 31`, frequency (`weekly`/`monthly`/`yearly`), category. Checks for active duplicate via `LOWER(name)` (returns `status: "already_exists"` if found). Inserts row and logs `add_recurring_expense`. |
| `modify_recurring_expense` | `True` | `bank.modify_recurring_expense` | Updates fields on an active recurring expense. | Validates provided fields; checks active row by `(recurring_id, account_id)` (returns `not_found` if missing). Updates row + `updated_at = now()`, logs `modify_recurring_expense`. |
| `remove_recurring_expense` | `True` | `bank.remove_recurring_expense` | Deactivates recurring expense while preserving history. | Requires `recurring_id` or `name`. By ID: sets `active = FALSE`. By name: tries exact case-insensitive match, then word-set subset match (e.g. `"gym membership"` -> `"Gym"`). Returns `ambiguous` if >1 match, `not_found` if 0. Logs `deactivate_recurring_expense`. |

### Income Writes

| Tool | Confirm | Delegate | What It Does | How It Achieves Result |
| :--- | :--- | :--- | :--- | :--- |
| `add_income` | `True` | `bank.add_income` | Records manual income and adds to balance. | Validates `amount > 0`, non-empty category, currency match with account, ISO date (default today). Inserts `bank_transactions` (`tx_type='income'`, `record_source='manual'`), runs `balance = balance + amount`, logs `add_manual_income`. |
| `modify_income` | `True` | `bank.modify_income` | Edits existing income and adjusts balance by delta. | Requires >=1 field and `amount > 0` if set. Locks active income row (`FOR UPDATE`); updates fields, runs `balance = balance + (new_amount - old_amount)`, logs `modify_income`. |
| `remove_income` | `True` | `bank.remove_income` | Soft-deletes (voids) income and subtracts from balance. | Locks active income row (`FOR UPDATE`); sets `deleted_at = now()`, `void_reason = reason`, runs `balance = balance - old_amount`, logs `soft_delete_income`. |

### Recurring Income Writes

| Tool | Confirm | Delegate | What It Does | How It Achieves Result |
| :--- | :--- | :--- | :--- | :--- |
| `add_recurring_income` | `True` | `bank.add_recurring_income` | Creates active recurring income source (e.g. BAföG, Minijob). | Validates `amount > 0`, `1 <= pay_day <= 31`, non-empty category, frequency (`weekly`/`monthly`/`yearly`). Inserts `bank_recurring_income` row and logs `add_recurring_income`. |
| `modify_recurring_income` | `True` | `bank.modify_recurring_income` | Updates fields on an active recurring income item. | Requires >=1 field; validates numeric/enum constraints. Checks active row by `(recurring_id, account_id)`, updates row + `updated_at = now()`, logs `modify_recurring_income`. |
| `remove_recurring_income` | `True` | `bank.remove_recurring_income` | Deactivates recurring income while preserving history. | Requires `recurring_id` or `name`. Sets `active = FALSE` via ID or exact `LOWER(name)` match. Logs `deactivate_recurring_income`. |

### Budget, Review & Savings Goal Writes

| Tool | Confirm | Delegate | What It Does | How It Achieves Result |
| :--- | :--- | :--- | :--- | :--- |
| `set_budget` | `True` | `bank.set_budget` | Creates or updates monthly category budget. | Validates `amount > 0`, category, `YYYY-MM` period (default current month), currency. Fetches prior value for audit, executes PostgreSQL `INSERT ... ON CONFLICT (account_id, category, period) DO UPDATE`, logs `set_budget`. |
| `mark_transaction_reviewed` | `False` | `bank.mark_transaction_reviewed` | Marks transaction reviewed and optionally recategorizes it. | Validates optional category; updates active `bank_transactions` setting `reviewed = TRUE`, `reviewed_at = now()`, and `category`. Logs `mark_reviewed` with optional `note`. |
| `create_savings_goal` | `True` | `bank.create_savings_goal` | Creates savings target with future deadline. | Validates `target_amount > 0`, `initial_amount >= 0`, `target_date > today`. Inserts into `bank_savings_goals`, computes `remaining_amount` and `required_daily_savings = remaining / max(1, days_left)`, logs `create_savings_goal`. |

---

## Planning Tools (`planning_tools.py` — 8 Tools, `ToolKind.PLAN`)

### Shared Planning Helpers (`finance_services.py`)
- `_remaining_recurring_in_month`: Sums active recurring items due strictly after `ref_date` through `month_end`. Monthly items clamp `day_key` (`billing_day` / `pay_day`) to `month_end.day`; weekly items multiply `amount * ((month_end - ref_date).days // 7)`.
- `_remaining_expected_income_in_month`: Sums `monthly` (clamped `expected_day`) and `once` (`expected_on`) deposits strictly after `ref_date` through `month_end`.
- `_recurring_already_paid`: Matches recorded expenses to recurring items by exact `(category, round(amount, 2))` tuple (non-weekly capped at 1 match; weekly matches all) so fixed bills are excluded from daily variable spend extrapolation.

### Tool Breakdown

| Tool | Delegate | What It Does | How It Achieves Result |
| :--- | :--- | :--- | :--- |
| `calculate_daily_spending_limit` | `FinanceService.calculate_daily_spending_limit` | Computes safe daily discretionary spend for rest of month. | `days_remaining = max(1, (month_end - ref_date).days + 1)`. Pulls `available_balance`, upcoming recurring bills, and upcoming expected + recurring income. `discretionary_pool = available_balance + upcoming_income - upcoming_bills`. Returns `max(0.0, discretionary_pool) / days_remaining`. |
| `forecast_end_of_month_balance` | `ForecastService.forecast_end_of_month_balance` | Projects month-end balance from variable pace + upcoming scheduled items (current month only). | Rejects non-current periods with `ValueError`. Pulls balance, MTD expenses (`limit=500`), active recurring bills/income, expected deposits. Subtracts `_recurring_already_paid` from `spent_mtd` to compute `daily_variable_pace = (spent_mtd - bills_paid) / days_elapsed`. Projects `projected_eom = available_balance + upcoming_income - upcoming_bills - (daily_variable_pace * days_remaining)` and flags `risk_of_deficit = projected_eom < 0`. |
| `predict_overspending` | `ForecastService.predict_overspending` | Detects budgeted categories likely to breach monthly limit. | Pulls `get_budget_status`, active recurring bills, and month expenses (`limit=500`). For each category with `budgeted > 0`, isolates `paid` bills, `upcoming` bills, and variable spend: `projected = paid + upcoming + ((actual - paid) / days_elapsed) * days_in_month`. Flags categories where `projected - budgeted > 0`, plus `already_breached = actual > budgeted`. |
| `recommend_budget_adjustments` | `BudgetOptimizerService.recommend_budget_adjustments` | Suggests category cuts to cover overrun + optional savings goal. | Rejects `target_savings < 0`. Sums `projected_overrun` from `predict_overspending` + `target_savings` -> `needed_cut`. Greedily trims fixed priority list `("entertainment", "clothing", "subscriptions", "food", "other")`, capping each cut at `25%` of `budgeted` (or `actual` if unbudgeted). Reports `achievable_reduction` and `unmet_gap`. |
| `simulate_budget_scenario` | `ScenarioService.simulate_budget_scenario` | Runs what-if spend/income deltas against current month forecast. | Calls `forecast_end_of_month_balance` for baseline (inherits current-month-only rule). Sums `category_deltas` -> `total_expense_delta`, computes `net_impact = income_delta - total_expense_delta`, `scenario_eom = baseline_eom + net_impact`, and `avoids_deficit = baseline["risk_of_deficit"] and scenario_eom >= 0`. |
| `compare_monthly_spending` | `bank.compare_monthly_spending` | Compares total and per-category spending between two months (defaults current vs previous month). | Bypasses `finance_services.py`. Runs grouped `SUM(amount)` queries on active expenses for `current_period` and `previous_period` (optional `category` filter). Unions categories and computes `delta` and `delta_percent` per category and overall. |
| `find_subscription_savings` | `SubscriptionRulesService.find_subscription_savings` | Lists potentially cancellable subscriptions + monthly/annual savings (read-only). | Fetches active `recurring_expenses`. **Rule 1 (`multiple_in_category`)**: flags all items in `subscriptions` or `entertainment` if count > 1. **Rule 2 (`discretionary_subscription`)**: flags remaining `subscriptions` items. Computes monthly saving via `SimulatedBank._monthly_equivalent` and item annual saving via `amount * {weekly: 52, monthly: 12, yearly: 1}`. Returns `requires_user_confirmation: True`. |
| `calculate_emergency_buffer` | `FinanceService.calculate_emergency_buffer` | Estimates days of essential spend covered by available balance. | Clamps `window = max(7, lookback_days)`. Sums spending over `[today - window, today]` for `essential_categories` (default `["housing", "food", "transport", "utilities", "health"]`). Computes `daily_burn = essential_total / window` and `estimated_days_covered = max(0.0, available_balance) / daily_burn` (`None` if `daily_burn <= 0`). |

---
