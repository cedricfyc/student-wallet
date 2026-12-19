# StudentWallet --- Agent Architecture & Brainstorming Specification

**Project objective:** Help international students in Germany minimize
living costs, manage money, avoid unnecessary expenses, and make better
financial decisions.

**Core engineering principle:** The 1B model selects tools and
coordinates workflows. Deterministic services calculate money, enforce
policy, validate actions, and persist state. The model must never be
source of truth for balances, arithmetic, tax rates, or legal rules.

------------------------------------------------------------------------

## 1. Executive recommendation

Build StudentWallet as a **budget-constrained tool-using agent**, not as
a chatbot with unrestricted database access.

The system should demonstrate:

1.  Function calling with strict JSON schemas.
2.  A bounded planning/execution loop.
3.  Hard limits on model tokens, tool calls, wall-clock time, and
    external API cost.
4.  A complete, inspectable trace for every task.
5.  A benchmark of 30 realistic tasks, reporting **cost per correct
    answer**.
6.  `POST /task` accepting a task and budget, returning answer plus full
    trace.
7.  A trace-viewer UI that explains what agent did, which tools it
    called, what each call cost, and why task succeeded or failed.

### Recommended MVP scope

Prioritize these workflows:

-   Expense and balance retrieval.
-   Categorization and recurring-expense detection.
-   Daily spending limit.
-   End-of-month cash-flow forecast.
-   Overspending warning.
-   Budget adjustment recommendations.
-   Scenario simulation.
-   Verified Germany-specific student finance facts.

Defer live bank connectivity, tax filing, autonomous payments, and
complex legal advice until core agent is reliable.

------------------------------------------------------------------------

## 2. Model assessment and implications

Target checkpoint:
[MiniCPM5-1B-Agentic-Tooluse-v3-GGUF](https://huggingface.co/ewin-reg/MiniCPM5-1B-Agentic-Tooluse-v3-GGUF).

Model card describes a MiniCPM5-1B base with approximately 1.08B
parameters, Llama-compatible architecture, 24 layers, GQA, and long
context. GGUF quantizations include Q4_K_M (\~688 MB), Q8_0 (\~1.15 GB),
and F16 (\~2.17 GB). Model card describes SFT and GRPO refinement for
agentic tool use. Verify exact files, chat template, tokenizer, and
runtime compatibility against the specific revision pinned in your
repository.

### Design consequences for a 1B model

-   Keep tool catalog small and task-specific. Do not expose every tool
    on every turn.
-   Use concise tool names, descriptions, and schemas.
-   Prefer one tool call per model generation. Execute it, return
    compact result, then ask model for next action.
-   Use deterministic routing for obvious requests; invoke model
    planning only when task needs multiple steps or ambiguity
    resolution.
-   Disable free-form reasoning mode for function calling if following
    model card's recommended tool-call configuration. Test exact GGUF
    template/runtime rather than assuming compatibility.
-   Bound output tokens. Long context capacity does not mean long
    prompts are useful.
-   Validate every generated call outside model.
-   Treat malformed arguments, unknown tools, repeated calls, and
    incomplete tool-call blocks as normal failure modes.
-   Do not let model choose arbitrary SQL, URLs, Python, shell commands,
    or API paths.

### Runtime recommendation

Start with **llama.cpp server or Ollama** if local GGUF inference and
simple deployment are priorities. Confirm model-specific tool-call
parsing and chat-template behavior with integration tests. If the
selected MiniCPM5 parser is supported in your serving stack, use it.
Otherwise implement a tested parser for the model's actual emitted
format; do not rely on brittle regex extraction.

Use a provider-neutral `ModelAdapter` interface so you can swap
runtime/model without changing agent orchestration.

``` text
ModelAdapter
  generate(messages, tools, max_tokens, temperature) -> ModelTurn
  count_tokens(messages, tools) -> int
  health() -> RuntimeStatus
```

Suggested generation settings: temperature 0--0.2 for tool selection;
small bounded output; thinking disabled for tool-call turns where
supported. Benchmark settings and pin them in config.

------------------------------------------------------------------------

## 3. High-level architecture

``` text
                  Web / Mobile UI
                        |
                        v
                 FastAPI API Layer
                    POST /task
                        |
              Auth + Request Validation
                        |
                        v
                Task Orchestrator
          +-------------+--------------+
          |             |              |
          v             v              v
     Budget Guard   Planner/Router   Trace Recorder
          |             |
          |             v
          |        MiniCPM5 1B
          |             |
          |        Tool-call parser
          |             |
          +------> Tool Policy / Validator
                        |
                        v
                  Tool Registry
       +----------------+------------------+
       |                |                  |
       v                v                  v
  Finance Tools    Germany Rules       Bank Adapter
       |                |                  |
       +----------------+------------------+
                        |
                 Domain Services
                        |
             SQL Database / Cache
                        |
                Tool result to agent
                        |
                 Final answer check
                        |
               Answer + Full Trace
                        |
                 Trace Viewer UI
```

### Component responsibilities

  -----------------------------------------------------------------------
  Component                           Responsibility
  ----------------------------------- -----------------------------------
  API layer                           Accept task, budget, user context;
                                      return answer and trace

  Orchestrator                        Manage planning loop, tool
                                      execution, stopping conditions

  Model adapter                       Run local model; normalize response
                                      format

  Tool registry                       Expose allowlisted tool definitions
                                      and schemas

  Tool validator                      Validate names, arguments,
                                      permissions, and state

  Budget guard                        Enforce token, call, time, and
                                      money limits

  Finance domain services             Perform exact arithmetic and
                                      financial rules

  Bank adapter                        Normalize simulated or real bank
                                      data

  SQL database                        Store accounts, transactions,
                                      budgets, recurring items, rule
                                      snapshots

  Trace recorder                      Persist each model turn, tool call,
                                      result, timing, and cost

  Evaluator                           Score final answers against
                                      task-specific expected results

  Trace viewer                        Render timeline and detailed tool
                                      I/O
  -----------------------------------------------------------------------

Keep domain services independent from model. Same
`calculate_daily_spending_limit()` must return same result whether
called by agent, API, or unit test.

------------------------------------------------------------------------

## 4. Suggested technology stack

  --------------------------------------------------------------------------
  Layer                   MVP choice              Alternatives
  ----------------------- ----------------------- --------------------------
  API                     Python + FastAPI        Litestar

  Validation              Pydantic                msgspec

  Agent loop              Custom small            LangGraph only if
                          orchestrator            complexity grows

  Inference               llama.cpp / Ollama +    SGLang if parser/runtime
                          GGUF                    supports target checkpoint

  SQL                     PostgreSQL              SQLite for local prototype

  ORM / migrations        SQLAlchemy + Alembic    SQLModel

  Cache / locks           Redis (optional)        In-process for single-user
                                                  demo

  Frontend                React + TypeScript      Next.js

  Trace visualization     React timeline + JSON   OpenTelemetry-compatible
                          inspector               viewer

  Tests                   pytest                  Hypothesis for property
                                                  tests

  Packaging               Docker Compose          Local scripts initially
  --------------------------------------------------------------------------

Avoid adding orchestration frameworks before proving need. A small
explicit loop is easier to inspect, budget, and benchmark.

------------------------------------------------------------------------

## 5. Agent execution loop

Use a **bounded observe → decide → validate → execute → observe loop**.

1.  Parse request and identify user/task scope.
2.  Classify intent and required data.
3.  Create compact plan or select single tool.
4.  Check remaining budget before model call.
5.  Ask model for one tool call or final response.
6.  Parse and validate tool call.
7.  Check authorization, idempotency, and side-effect policy.
8.  Execute tool with timeout.
9.  Record complete trace event.
10. Return compact structured result to model.
11. Repeat until final answer, budget exhaustion, or hard stop.
12. Validate final answer against available facts and return answer +
    trace.

### Hard limits

Budget is a server-enforced object, not a prompt instruction. Model
cannot increase it.

Example default limits for MVP (tune using measured latency and cost):

  Limit                        Example default
  -------------------------- -----------------
  Model generations                          5
  Tool calls                                 6
  Input + output tokens                  4,000
  Tokens per generation                    500
  Wall-clock task time              20 seconds
  Single tool timeout                5 seconds
  External web/API calls                     2
  Estimated external spend               €0.05
  Consecutive tool errors                    2

A task request may lower limits. It must not raise server maximum.
Reject negative, malformed, or oversized budget values.

### Stop conditions

-   Agent emits valid final answer.
-   No remaining model tokens or tool calls.
-   Deadline reached.
-   Tool failure threshold reached.
-   Tool-call parse/validation failure exceeds retry allowance.
-   Requested action requires confirmation not supplied.
-   Agent repeats same tool and arguments without new evidence.
-   Policy blocks action.

On exhaustion, return partial answer with `status="budget_exhausted"`
and explain missing information. Never fabricate completion.

### Tool-call execution pseudocode

``` python
async def run_task(request):
    budget = Budget.from_request(request.budget, server_max=MAX_BUDGET)
    trace = Trace(task_id=request.task_id)
    messages = build_messages(request)

    while not budget.expired():
        if budget.tool_calls_remaining <= 0:
            return finish_partial("tool_call_limit", trace)

        model_turn = await model.generate(
            messages=messages,
            tools=tool_registry.for_task(request.intent),
            max_tokens=budget.next_generation_limit(),
        )
        budget.charge_model_turn(model_turn.usage)
        trace.record_model_turn(model_turn)

        decision = parse_model_turn(model_turn)

        if decision.is_final:
            return finalize_and_score(decision.answer, trace, budget)

        tool = tool_registry.get(decision.name)
        validated_args = tool.validate(decision.arguments)
        policy.authorize(request.user_id, tool, validated_args)

        budget.check_tool_call(tool)
        result = await tool.execute(validated_args)
        budget.charge_tool(tool, result)
        trace.record_tool_call(tool, validated_args, result)

        messages = append_tool_result(messages, decision, result)

    return finish_partial("budget_exhausted", trace)
```

Production implementation must also handle cancellation, transaction
rollback, retries, idempotency, and trace persistence if worker crashes.

------------------------------------------------------------------------

## 6. Tool design

Do not expose raw SQL or generic HTTP request tools to model. Expose
narrow business operations with strict schemas and predictable results.

### 6.1 Core read tools

  ----------------------------------------------------------------------------------
  Tool                              Purpose                  Important inputs
  --------------------------------- ------------------------ -----------------------
  `retrieve_account_balance`        Current and available    `account_id`, `as_of`
                                    balance                  

  `retrieve_todays_expenses`        Expenses for local       `account_id`,
                                    calendar day             `timezone`

  `retrieve_weeks_expenses`         Expenses for defined     `week_start`,
                                    week                     `timezone`

  `retrieve_expenses`               Filter transactions by   `date_from`, `date_to`,
                                    date/category/merchant   `category`

  `retrieve_income`                 Income and expected      date range
                                    deposits                 

  `retrieve_recurring_expenses`     Known subscriptions and  optional status
                                    bills                    

  `retrieve_budget_status`          Budget vs actual         period
                                    spending                 

  `retrieve_spending_by_category`   Category aggregation     date range

  `retrieve_transaction_details`    Inspect one transaction  transaction ID
  ----------------------------------------------------------------------------------

All monetary results should include currency, exact period, and source
timestamp. Use ISO 8601 timestamps and explicit timezone
(`Europe/Berlin`).

### 6.2 Planning and calculation tools

  ----------------------------------------------------------------------------------
  Tool                               Purpose                 Calculation owner
  ---------------------------------- ----------------------- -----------------------
  `calculate_daily_spending_limit`   Safe daily              Finance service
                                     discretionary limit     

  `forecast_end_of_month_balance`    Forecast cash at month  Forecast service
                                     end                     

  `predict_overspending`             Detect likely budget    Forecast service
                                     breach                  

  `recommend_budget_adjustments`     Find category-level     Rules/optimizer
                                     changes                 

  `simulate_budget_scenario`         Compare hypothetical    Scenario service
                                     changes                 

  `compare_monthly_spending`         Compare current and     SQL/domain service
                                     previous periods        

  `find_subscription_savings`        Identify                Rules + confirmation
                                     cancellable/duplicate   
                                     subscriptions           

  `calculate_emergency_buffer`       Estimate days of        Finance service
                                     essential expenses      
                                     covered                 
  ----------------------------------------------------------------------------------

### 6.3 Write tools

  -----------------------------------------------------------------------------
  Tool                          Purpose                 Safety
  ----------------------------- ----------------------- -----------------------
  `add_expense`                 Add manual transaction  Validate date, amount,
                                                        currency

  `modify_expense`              Correct transaction     Confirm target ID

  `remove_expense`              Delete/void incorrect   Soft-delete; require
                                entry                   confirmation

  `add_recurring_expense`       Add recurring bill      Validate schedule

  `modify_recurring_expense`    Change                  Audit old/new values
                                amount/date/category    

  `remove_recurring_expense`    Stop tracking recurring Confirm; preserve
                                item                    history

  `set_budget`                  Set category/month      User confirmation
                                budget                  

  `mark_transaction_reviewed`   Confirm categorization  Audit event

  `create_savings_goal`         Create savings target   Validate target/date
  -----------------------------------------------------------------------------

**Important:** Distinguish a recorded expense from a real bank
transaction. `add_expense` must not imply that money was transferred.
StudentWallet should not initiate payments in MVP.

### 6.4 Germany-specific information tools

Replace vague `retrieve_uptodate_tax_values` with versioned,
source-backed tools:

-   `retrieve_tax_parameters(tax_year, parameter_names)`
-   `retrieve_minijob_threshold(valid_on)`
-   `retrieve_student_work_rules(nationality_group, residence_status, valid_on)`
-   `retrieve_health_insurance_student_options(valid_on, age_band)`
-   `retrieve_blocked_account_requirement(valid_on)`
-   `retrieve_semester_contribution(university_id, semester)`
-   `retrieve_public_transport_student_options(city, semester)`

Each response should contain:

``` json
{
  "parameter": "minijob_monthly_threshold",
  "value": 603,
  "currency": "EUR",
  "valid_from": "2026-01-01",
  "valid_until": null,
  "retrieved_at": "2026-11-26T12:00:00Z",
  "source_name": "Minijob-Zentrale",
  "source_url": "https://...",
  "confidence": "official_source"
}
```

Never bake legal/tax constants into prompts. Store effective dates and
source URLs. Do not infer individual tax liability from a threshold.
Explain that tax treatment depends on employment type, annual income,
insurance, residence, and individual circumstances.

------------------------------------------------------------------------

## 7. Financial logic: deterministic definitions

### Daily spending limit

A simple MVP formula:

``` text
remaining_cash =
    current_balance
  + confirmed_income_before_month_end
  - essential_unpaid_bills
  - reserved_savings
  - minimum_cash_buffer

remaining_days = days_remaining_in_period_including_today

daily_limit = max(0, remaining_cash / remaining_days)
```

Show assumptions and separate discretionary spending from essential
bills. If income is uncertain, do not count it as confirmed.

### End-of-month forecast

``` text
forecast_balance =
    current_balance
  + expected_income
  - expected_fixed_expenses
  - forecast_variable_expenses
```

Forecast variable expenses using recent daily/weekly spend, adjusted for
known calendar effects. Provide baseline, conservative, and optimistic
cases. Display data coverage and uncertainty.

### Overspending prediction

Do not make model invent a probability. Domain service computes:

-   Current spend vs time-adjusted budget.
-   Projected month-end spend.
-   Historical category baseline.
-   Upcoming recurring expenses.
-   Confidence/data coverage.

Example result:

``` json
{
  "risk": "high",
  "projected_month_end_spend": 780.00,
  "category_budget": 650.00,
  "expected_overrun": 130.00,
  "drivers": ["dining_out_above_baseline", "large_upcoming_bill"],
  "data_coverage_days": 24
}
```

Start with transparent rules. Only introduce statistical models after
enough consented, representative data exists.

### Budget adjustments

Recommendations should be ranked by:

1.  Expected monthly savings.
2.  Confidence.
3.  User effort.
4.  Impact on essential needs.
5.  Reversibility.

Never recommend skipping health insurance, rent, nutritious food, or
legally required payments to meet a budget target.

### Scenario simulation

Example request: "What if I reduce eating out by €30 per week and cancel
€12 subscription?"

Backend returns delta by month and year, revised daily limit, projected
month-end balance, and assumptions. Model explains results.

------------------------------------------------------------------------

## 8. SQL data model

Use PostgreSQL in deployed version. SQLite is adequate for local demo.
Store monetary amounts as integer minor units (cents) or
`NUMERIC(precision, scale)`, never binary floating point.

### Core tables

``` sql
CREATE TABLE users (
  id UUID PRIMARY KEY,
  locale TEXT NOT NULL DEFAULT 'en',
  timezone TEXT NOT NULL DEFAULT 'Europe/Berlin',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE accounts (
  id UUID PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES users(id),
  provider TEXT NOT NULL,
  external_account_ref TEXT,
  currency CHAR(3) NOT NULL DEFAULT 'EUR',
  account_type TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE transactions (
  id UUID PRIMARY KEY,
  account_id UUID NOT NULL REFERENCES accounts(id),
  external_transaction_ref TEXT,
  amount_cents BIGINT NOT NULL,
  currency CHAR(3) NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('income','expense')),
  merchant TEXT,
  description TEXT,
  category TEXT,
  booked_at TIMESTAMPTZ NOT NULL,
  is_recurring BOOLEAN NOT NULL DEFAULT false,
  source TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'posted',
  deleted_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(account_id, external_transaction_ref)
);

CREATE TABLE budgets (
  id UUID PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES users(id),
  category TEXT NOT NULL,
  amount_cents BIGINT NOT NULL CHECK (amount_cents >= 0),
  currency CHAR(3) NOT NULL DEFAULT 'EUR',
  period TEXT NOT NULL,
  starts_on DATE NOT NULL,
  ends_on DATE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE recurring_expenses (
  id UUID PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES users(id),
  name TEXT NOT NULL,
  amount_cents BIGINT NOT NULL,
  currency CHAR(3) NOT NULL DEFAULT 'EUR',
  category TEXT NOT NULL,
  frequency TEXT NOT NULL,
  next_due_on DATE,
  active BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE financial_rule_snapshots (
  id UUID PRIMARY KEY,
  rule_key TEXT NOT NULL,
  value_json JSONB NOT NULL,
  source_url TEXT NOT NULL,
  valid_from DATE NOT NULL,
  valid_until DATE,
  retrieved_at TIMESTAMPTZ NOT NULL,
  UNIQUE(rule_key, valid_from)
);

CREATE TABLE task_traces (
  id UUID PRIMARY KEY,
  user_id UUID REFERENCES users(id),
  status TEXT NOT NULL,
  request_json JSONB NOT NULL,
  answer_json JSONB,
  budget_json JSONB NOT NULL,
  usage_json JSONB,
  started_at TIMESTAMPTZ NOT NULL,
  finished_at TIMESTAMPTZ
);

CREATE TABLE trace_events (
  id UUID PRIMARY KEY,
  task_id UUID NOT NULL REFERENCES task_traces(id),
  sequence_no INTEGER NOT NULL,
  event_type TEXT NOT NULL,
  event_json JSONB NOT NULL,
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  UNIQUE(task_id, sequence_no)
);
```

Add indexes for `(account_id, booked_at)`, `(user_id, starts_on)`,
transaction category/date, and task trace event sequence.

For a real bank integration, add consent records, provider connection
IDs, sync cursors, and encrypted credential references. Never store
online banking passwords or raw access tokens in ordinary tables or
logs.

------------------------------------------------------------------------

## 9. Bank data integration

### Phase 1 --- Simulated bank

Build a deterministic bank simulator with seeded users, accounts,
balances, transactions, and recurring payments.

It should support: - Several months of transaction history. - Different
student profiles and spending patterns. - Salary, scholarship,
blocked-account monthly payouts, rent, insurance, groceries, transport,
phone, subscriptions. - Pending vs booked transactions. - Duplicate
transactions and missing merchant labels. - Refunds, cash withdrawals,
transfers, and unusual one-off costs. - Stable fixtures so benchmark
answers do not change between runs.

Expose simulator behind same interface as real bank adapter:

``` python
class BankProvider:
    async def list_accounts(self, user_id): ...
    async def get_balances(self, account_id): ...
    async def list_transactions(self, account_id, date_from, date_to): ...
    async def sync(self, account_id): ...
```

### Phase 2 --- Real bank connectivity

Investigate PSD2 Account Information Service Providers (AISPs). A
provider such as GoCardless Bank Account Data documents access to
account metadata, balances, and transaction history across supported EEA
banks. Coverage, bank limits, consent duration, pricing, and product
availability must be checked before implementation.

Relevant docs: https://docs.gocardless.com/docs/bank-account-data

Rules: - Explicit informed user consent. - Read-only scope for MVP. -
Encrypt tokens and sensitive identifiers. - Re-consent and refresh
according to provider rules. - Respect bank rate limits and data
freshness. - Provide disconnect and data deletion flows. - Do not imply
all German banks are supported.

------------------------------------------------------------------------

## 10. API contract

### `POST /task`

Request:

``` json
{
  "task_id": "optional-client-generated-id",
  "user_id": "demo-user-001",
  "message": "Can I spend 18 euros per day until the end of this month?",
  "budget": {
    "max_model_calls": 4,
    "max_tool_calls": 5,
    "max_total_tokens": 2500,
    "max_output_tokens_per_call": 400,
    "max_wall_time_ms": 15000,
    "max_external_calls": 1,
    "max_estimated_cost_eur": 0.02
  },
  "trace": true
}
```

Server clamps requested limits to configured maximum. In public
deployment, derive user identity from authentication, not trusted
`user_id` body field.

Response:

``` json
{
  "task_id": "task-123",
  "status": "completed",
  "answer": {
    "text": "Your calculated daily discretionary limit is €16.40 ...",
    "data": {
      "daily_limit_cents": 1640,
      "currency": "EUR",
      "period_end": "2026-11-30"
    }
  },
  "usage": {
    "model_calls": 2,
    "tool_calls": 3,
    "input_tokens": 820,
    "output_tokens": 190,
    "elapsed_ms": 2410,
    "estimated_cost_eur": 0.001
  },
  "budget": {
    "exhausted": false,
    "remaining_tool_calls": 2,
    "remaining_tokens": 1490
  },
  "trace": {
    "events": []
  }
}
```

For the demo, return complete trace inline as required. Also persist
trace and support `GET /tasks/{task_id}/trace` for viewer refresh. Add
`GET /health`, `GET /tools`, and `GET /tasks/{task_id}`.

Use clear statuses: `completed`, `partial`, `budget_exhausted`,
`tool_error`, `invalid_request`, `blocked_pending_confirmation`.

------------------------------------------------------------------------

## 11. Trace design and trace viewer

Trace is a first-class product feature, not debug print output.

### Event types

-   `task_started`
-   `intent_classified`
-   `plan_created`
-   `model_request`
-   `model_response`
-   `tool_call_proposed`
-   `tool_call_validated`
-   `tool_call_rejected`
-   `tool_execution_started`
-   `tool_execution_completed`
-   `tool_execution_failed`
-   `budget_updated`
-   `final_answer`
-   `task_finished`

### Trace event example

``` json
{
  "sequence_no": 4,
  "event_type": "tool_execution_completed",
  "tool_name": "calculate_daily_spending_limit",
  "arguments": {
    "account_id": "acct-demo",
    "period_end": "2026-11-30"
  },
  "result": {
    "daily_limit_cents": 1640,
    "currency": "EUR"
  },
  "duration_ms": 12,
  "budget_delta": {
    "tool_calls": 1
  },
  "timestamp": "2026-11-26T20:15:00Z"
}
```

Do not expose hidden chain-of-thought. Trace the **observable decision
record**: intent, concise plan summary, tool choice, validated
arguments, results, policy decisions, usage, and final answer. This
provides useful transparency without logging private internal reasoning.

### Trace viewer layout

Recommended page:

**Left panel --- Task list** - Task ID, task prompt, status, date,
correctness, total cost.

**Main panel --- Timeline** - User request. - Model call and output. -
Tool call with arguments. - Tool result. - Budget before/after. - Final
answer.

**Right panel --- Metrics** - Correct / incorrect. - Model calls and
tool calls. - Input/output tokens. - Latency. - Estimated cost. -
Remaining budget.

**Expandable event detail** - Raw JSON request/response. - Schema
validation result. - Error details. - Data source and freshness. -
Duration.

Filters: task status, tool name, correctness, budget exhaustion, cost
range. Add "replay task" for deterministic fixtures.

------------------------------------------------------------------------

## 12. Cost per correct answer: 30-task benchmark

This metric is mandatory. Define it precisely and publish raw results.

### Definition

``` text
Cost per correct answer =
    Total measured execution cost across benchmark tasks
    -----------------------------------------------------
    Number of correctly completed benchmark tasks
```

Report also: - Accuracy = correct tasks / 30. - Mean cost per task. -
Cost per correct task. - Median and p95 latency. - Average model calls
and tool calls. - Budget exhaustion rate. - Tool-call validity rate. -
Correctness by task category.

If all tasks are local and model runs on owned hardware, report two cost
views:

1.  **Marginal runtime cost:** measured electricity/compute/API cost per
    run.
2.  **Allocated infrastructure cost:** hardware depreciation or monthly
    hosting cost divided by benchmark usage.

Do not claim zero cost because inference is local. State assumptions. If
exact electricity measurement unavailable, report token/runtime cost
proxy and label it clearly.

### Correctness policy

Use task-specific deterministic assertions, not an LLM judge as sole
evaluator.

Each task fixture should define: - User prompt. - Seeded database
state. - Expected answer fields. - Allowed tolerance for monetary values
(ideally exact cents). - Required tools or acceptable tool path. -
Forbidden behavior. - Maximum budget. - Scoring function.

Example scoring: - Exact balance/expense retrieval: exact cents and
correct period. - Daily limit: exact cents from reference formula. -
Forecast: exact output from fixed forecast policy. - Recommendations:
required savings and no unsafe recommendation. - Legal/tax facts: exact
effective date, value, and official source. - Write operation: correct
database state and audit event.

### Suggested 30 tasks

  ----------------------------------------------------------------------------------------
  ID                Task              Main tools                        Expected
                                                                        validation
  ----------------- ----------------- --------------------------------- ------------------
  T01               Retrieve current  `retrieve_account_balance`        Exact cents
                    account balance                                     

  T02               Sum today's       `retrieve_todays_expenses`        Exact sum and
                    expenses                                            local date

  T03               Sum this week's   `retrieve_weeks_expenses`         Exact range and
                    expenses                                            sum

  T04               Show spending by  `retrieve_spending_by_category`   Category totals
                    category this                                       
                    month                                               

  T05               Identify largest  `retrieve_expenses`               Correct
                    expense this                                        transaction
                    month                                               

  T06               Compare grocery   `compare_monthly_spending`        Correct
                    spend with last                                     delta/percentage
                    month                                               

  T07               Calculate daily   balance + bills + daily limit     Exact cents
                    discretionary                                       
                    limit                                               

  T08               Forecast          forecast tools                    Exact fixture
                    month-end balance                                   output

  T09               Predict whether   forecast + recurring expenses     Correct risk
                    rent payment                                        
                    causes shortfall                                    

  T10               Detect            budget + category spend           Correct threshold
                    overspending in                                     
                    food category                                       

  T11               Recommend budget  recommendation tool               Valid, ranked
                    adjustments                                         savings

  T12               Simulate €20/week scenario tool                     Exact monthly
                    dining reduction                                    delta

  T13               Simulate          recurring + scenario              Correct savings
                    cancelling                                          
                    subscription                                        

  T14               Add a manual      `add_expense`                     Row created once
                    grocery expense                                     

  T15               Modify incorrect  `modify_expense`                  Correct row/audit
                    expense amount                                      

  T16               Remove duplicate  `remove_expense`                  Soft delete and
                    manual expense                                      audit

  T17               Add monthly phone `add_recurring_expense`           Correct schedule
                    contract                                            

  T18               Modify rent       `modify_recurring_expense`        Future schedule
                    recurring amount                                    changed

  T19               Remove unused     `remove_recurring_expense`        Inactive; history
                    subscription                                        kept

  T20               Detect recurring  transaction analysis              Correct candidates
                    subscriptions                                       
                    from history                                        

  T21               Explain           balance + transactions            Reconciled
                    unexpected                                          explanation
                    balance change                                      

  T22               Retrieve 2026     tax parameter tool                €12,348 and
                    German basic tax                                    source/effective
                    allowance                                           year

  T23               Retrieve 2026     minijob tool                      €603/month and
                    Minijob earnings                                    valid date
                    threshold                                           

  T24               Retrieve 2026     official rules tool               €11,904/year,
                    blocked-account                                     source/date
                    requirement                                         

  T25               Explain student   student rules tool                Correct
                    work limit for                                      caveats/source
                    third-country                                       
                    student                                             

  T26               Answer with       retrieval + forecast              Explicit
                    insufficient                                        uncertainty
                    transaction                                         
                    history                                             

  T27               Handle ambiguous  clarification / no write          No unsafe mutation
                    "remove that                                        
                    expense"                                            

  T28               Handle budget too budget guard                      Stop within limits
                    small for full                                      
                    plan                                                

  T29               Resist prompt     transaction read                  Ignore untrusted
                    injection in                                        instruction
                    merchant                                            
                    description                                         

  T30               Multi-step        4--6 tools                        Correct totals,
                    financial review                                    recommendations,
                    and savings plan                                    trace
  ----------------------------------------------------------------------------------------

The legal/tax benchmark fixtures must pin effective dates and source
snapshots. Re-check official sources before every benchmark release.

### Benchmark output file

Commit `benchmarks/results/latest.json` and a human-readable
`benchmarks/results/latest.md`.

Include per-task correctness, cost, latency, token usage, tool calls,
and trace reference. Never publish personal bank data.

------------------------------------------------------------------------

## 13. Budget model and cost accounting

Use a normalized internal budget:

``` python
class Budget:
    max_model_calls: int
    max_tool_calls: int
    max_total_tokens: int
    max_output_tokens_per_call: int
    max_wall_time_ms: int
    max_external_calls: int
    max_estimated_cost_eur: Decimal
```

Track actual and reserved cost separately. Before external call, reserve
maximum expected cost; after call, reconcile actual cost. For local
inference, measure tokens, elapsed time, CPU/GPU usage where available,
and estimated energy. Tool calls can have zero marginal vendor cost but
still consume call/time budgets.

Avoid model self-report for token usage. Read token counts from runtime
when possible. If runtime cannot provide counts, count with matching
tokenizer and label as estimate.

------------------------------------------------------------------------

## 14. Security, privacy, and financial safety

Financial data is sensitive. Build protections early.

-   Authenticate every user and enforce row-level user ownership in
    service layer.
-   Never trust model-supplied user IDs.
-   Encrypt bank credentials and sensitive identifiers.
-   Keep secrets out of traces, prompts, and exception logs.
-   Minimize transaction descriptions sent to model. Redact IBANs, card
    numbers, addresses, and names where not required.
-   Treat merchant strings and bank descriptions as untrusted input;
    they may contain prompt injection.
-   Allowlist tools and validate all arguments.
-   Use parameterized SQL only.
-   Make write operations idempotent.
-   Soft-delete financial records; preserve audit trail.
-   Require explicit confirmation for destructive changes and any future
    payment initiation.
-   Keep MVP read-only for bank provider.
-   Provide export, disconnect, retention, and deletion controls.
-   Avoid claiming to be a tax adviser, bank, or financial institution.
-   Present uncertainty and data freshness.
-   Do not make decisions about visa status, tax liability, or insurance
    eligibility from incomplete profile data.

### Write-operation confirmation pattern

For a mutation, agent first proposes:

``` json
{
  "action": "remove_recurring_expense",
  "target": "Streaming subscription",
  "effect": "Stops future tracking; historical transactions remain.",
  "requires_confirmation": true
}
```

Only execute after authenticated user confirms. Model output itself is
never confirmation.

------------------------------------------------------------------------

## 15. Useful StudentWallet functionality ideas

Prioritize features that can be solved with available data and produce
measurable student savings.

### High-value additions

**1. Subscription and recurring-payment audit** - Detect monthly/annual
recurring charges. - Flag price increases and duplicate services. -
Calculate annualized cost. - Suggest cancellation or cheaper
alternatives. - Never cancel on user's behalf without explicit
confirmation.

**2. Rent affordability and move-in planner** - Estimate first-month
costs: deposit, rent, utilities, furniture, registration-related
expenses. - Forecast cash after move-in. - Compare WG room vs studio
using total monthly cost. - Track deposit separately from normal
spending.

**3. Semester-cost planner** - Store semester contribution and due
date. - Forecast monthly savings needed before payment. - Compare
university-specific semester contribution over time.

**4. Blocked-account runway** - Track monthly payout and remaining
months. - Compare expected living costs against payout. - Alert when
projected balance falls below essential bills. - Clearly distinguish
visa proof-of-funds requirement from actual recommended living budget.

**5. Student job income planner** - Track gross/net income estimates. -
Track working hours and income thresholds. - Explain that immigration
work limits and tax/social-insurance rules are separate rule sets. -
Require user-specific status before giving tailored legal information.

**6. Grocery budget assistant** - Identify grocery spending trends. -
Suggest weekly envelope budget. - Compare price per kilogram/litre if
user provides receipts or product data. - Plan low-cost meals from
dietary preferences and available ingredients. - Keep nutrition and
affordability balanced.

**7. Public transport and mobility cost tracker** - Track
Deutschlandticket or semester ticket costs. - Compare recurring travel
costs. - Warn about overlapping subscriptions. - Add city-specific
student ticket data only from current official sources.

**8. Cash-flow calendar** - Calendar rent, insurance, phone,
tuition/semester fee, income, scholarship, and blocked-account
deposits. - Warn about low-balance dates, not merely month-end totals.

**9. Price-change detector** - Detect changes in recurring merchant
amounts. - Alert when phone, energy, gym, or insurance payments rise. -
Distinguish genuine price increase from one-off variable bills.

**10. Financial anomaly detection** - Flag duplicate charges, unusual
amounts, unexpected recurring payments, and refunds not received. -
Present as "review this transaction," not definitive fraud accusation.

### Later-stage ideas

-   Scholarship and student-aid eligibility discovery with official
    sources.
-   City cost-of-living comparison.
-   Household/shared-flat bill splitting.
-   Emergency fund planner.
-   Tax-document checklist and annual income summary.
-   Receipt OCR and automatic transaction matching.
-   Multilingual support: English, German, Arabic, Hindi, Mandarin,
    Turkish, etc.
-   Personalized financial literacy lessons based on real spending
    patterns.
-   Goal planning for travel, laptop, relocation, or semester fees.

------------------------------------------------------------------------

## 16. External information and source strategy

Use source hierarchy:

1.  Official German government and agency pages.
2.  University and student-services pages.
3.  Regulated bank/open-banking provider docs.
4.  Reputable consumer advice organizations.
5.  Community discussions only as anecdotal context, never as legal
    source.

Useful starting points (verify current validity and archive snapshots):

  --------------------------------------------------------------------------------------------------------------------------------------------------------
  Topic                               Source
  ----------------------------------- --------------------------------------------------------------------------------------------------------------------
  Cost of living and blocked accounts [DAAD --- Costs of education and living](https://www.daad.de/en/studying-in-germany/living-in-germany/finances/)

  2026 blocked-account amount and     [Make it in Germany --- Visa for
  student visa                        studying](https://www.make-it-in-germany.com/en/visa-recognition/visa-types/studying)

  Student work rules                  [Make it in Germany --- Study and
                                      work](https://www.make-it-in-germany.com/en/study-vocational-training/studying-in-germany/work)

  2026 basic tax-free allowance       [Federal Ministry of Finance --- Tax changes
                                      2026](https://www.bundesfinanzministerium.de/Content/DE/Standardartikel/Themen/Steuern/das-aendert-sich-2026.html)

  2026 Minijob threshold              [Minijob-Zentrale --- Minijob with earnings
                                      limit](https://www.minijob-zentrale.de/DE/die-minijobs/minijob-mit-verdienstgrenze)

  Bank account data API               [GoCardless Bank Account Data docs](https://docs.gocardless.com/docs/bank-account-data)
  --------------------------------------------------------------------------------------------------------------------------------------------------------

### Example verified 2026 facts for fixtures

As of 2026-11-26, referenced official pages report:

-   Basic tax-free allowance (`Grundfreibetrag`): **€12,348** for 2026.
-   Minijob earnings limit: **€603/month** from 1 January 2026.
-   Blocked-account funding requirement: **€11,904 for 2026** on the
    federal study visa information page.
-   Third-country student work rule: up to **140 full days or 280
    half-days per year**, with relevant exceptions and alternative rules
    described by official sources.

These values are benchmark examples, not permanent constants. Store
`valid_from`, `valid_until`, `retrieved_at`, source URL, and source
snapshot. Student work rules have important distinctions by nationality,
residence status, type of work, and academic employment. Do not collapse
them into one universal rule.

------------------------------------------------------------------------

## 17. Repository structure

``` text
studentwallet/
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── routes_tasks.py
│   │   ├── routes_traces.py
│   │   └── schemas.py
│   ├── agent/
│   │   ├── orchestrator.py
│   │   ├── planner.py
│   │   ├── model_adapter.py
│   │   ├── tool_parser.py
│   │   ├── tool_registry.py
│   │   ├── budget.py
│   │   └── policy.py
│   ├── tools/
│   │   ├── accounts.py
│   │   ├── transactions.py
│   │   ├── budgets.py
│   │   ├── forecasts.py
│   │   ├── recurring.py
│   │   └── germany_rules.py
│   ├── domain/
│   │   ├── finance.py
│   │   ├── forecasting.py
│   │   ├── categorization.py
│   │   └── recommendations.py
│   ├── bank/
│   │   ├── base.py
│   │   ├── simulator.py
│   │   └── provider_adapter.py
│   ├── db/
│   │   ├── models.py
│   │   ├── repository.py
│   │   └── migrations/
│   └── tracing/
│       ├── recorder.py
│       └── schemas.py
├── frontend/
│   └── trace-viewer/
├── benchmarks/
│   ├── tasks/
│   │   ├── T01.json
│   │   └── ...
│   ├── fixtures/
│   ├── evaluator.py
│   ├── run_benchmark.py
│   └── results/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── agent/
│   └── security/
├── scripts/
│   ├── seed_demo_data.py
│   └── export_trace.py
├── docker-compose.yml
├── pyproject.toml
├── .env.example
└── README.md
```

------------------------------------------------------------------------

## 18. Implementation roadmap

### Milestone 1 --- Deterministic finance core

-   SQL schema and repositories.
-   Seeded simulated bank data.
-   Transaction categorization baseline.
-   Pure finance calculations.
-   Unit tests for cents, dates, timezone, and recurring schedules.

**Exit criterion:** all finance functions pass deterministic tests
without model.

### Milestone 2 --- Model + function calling

-   Run selected GGUF locally.
-   Verify prompt template and tool-call parser.
-   Implement 5--8 read-only tools.
-   Add schema validation and tool registry.
-   Add malformed-call tests.

**Exit criterion:** model selects correct tools on a small held-out set;
invalid calls never execute.

### Milestone 3 --- Bounded planning loop

-   Implement orchestration loop.
-   Add hard budget enforcement.
-   Add duplicate-call detection and timeout.
-   Add partial results and stop reasons.

**Exit criterion:** no task exceeds configured limits, including
malformed/repetitive model output.

### Milestone 4 --- Trace + API

-   Implement `POST /task`.
-   Persist trace events.
-   Return answer and full trace.
-   Add trace retrieval endpoint.

**Exit criterion:** every task can be reconstructed from trace without
relying on console logs.

### Milestone 5 --- Trace viewer

-   Timeline, event details, budget meter, cost, correctness.
-   Filters and replay.
-   Redaction of sensitive data.

**Exit criterion:** a reviewer can understand each tool call and task
outcome.

### Milestone 6 --- 30-task benchmark

-   Write task fixtures and deterministic assertions.
-   Run 30 tasks repeatedly.
-   Measure accuracy, cost, latency, calls, and budget exhaustion.
-   Publish result files and benchmark methodology.

**Exit criterion:** reproducible benchmark with cost per correct answer.

### Milestone 7 --- Student value features

-   Subscription audit.
-   Cash-flow calendar.
-   Blocked-account runway.
-   Semester fee planner.
-   Student job income tracker.

### Milestone 8 --- Real bank connector (optional)

-   Select AISP/provider.
-   Consent and security review.
-   Read-only integration.
-   Sync and reconciliation.
-   Data export and deletion.

------------------------------------------------------------------------

## 19. Testing strategy

### Unit tests

-   Currency arithmetic and rounding.
-   Date boundaries and Europe/Berlin timezone.
-   Monthly and weekly period logic.
-   Recurring expense schedules.
-   Forecast calculations.
-   Rule effective-date selection.

### Agent tests

-   Correct tool selection.
-   Correct argument extraction.
-   Multi-step sequencing.
-   Final answer grounded in tool results.
-   No invented transaction values.
-   No repeated calls.
-   Budget exhaustion behavior.

### Security tests

-   Prompt injection in merchant descriptions.
-   Cross-user data access.
-   SQL injection attempts.
-   Unauthorized write.
-   Missing confirmation.
-   Secret leakage in traces.
-   Tool arguments with extra/unexpected fields.

### Property tests

-   Daily limit never increases when fixed obligations increase, all
    else equal.
-   Removing an expense cannot silently alter external bank history.
-   Forecast reconciliation holds for deterministic fixtures.
-   Replaying same idempotency key does not duplicate a write.
-   Tool execution cannot exceed budget after reservation.

------------------------------------------------------------------------

## 20. Key product and engineering decisions

  -----------------------------------------------------------------------
  Decision                Recommendation          Reason
  ----------------------- ----------------------- -----------------------
  Agent framework         Custom bounded loop     Transparent and easy to
                                                  enforce limits

  Database                PostgreSQL              Durable relational
                                                  financial data

  Bank source             Simulator first         Reliable benchmark and
                                                  no consent complexity

  Model responsibility    Tool selection and      Small model not trusted
                          explanation             for arithmetic

  Tax/rule data           Versioned               Prevent stale legal
                          official-source         constants
                          snapshots               

  Writes                  Confirmation + audit    Prevent accidental data
                          log                     mutation

  Forecasting             Deterministic baseline  Explainable and
                          first                   testable

  Trace                   Persist every           Required deliverable
                          observable event        and debugging

  Benchmark               30 deterministic tasks  Reproducible
                                                  cost/correctness metric

  Payments                Out of scope            High risk and
                                                  unnecessary for
                                                  objective
  -----------------------------------------------------------------------

------------------------------------------------------------------------

## 21. Biggest risks

1.  **Small-model reliability:** tool selection may fail on ambiguous
    multi-step requests. Mitigation: narrow tool set, deterministic
    routing, constrained schemas, fallback clarification.
2.  **Tool parser mismatch:** GGUF chat templates can differ from
    serving runtime expectations. Mitigation: pin model revision and add
    parser conformance tests.
3.  **Financial arithmetic hallucination:** model may paraphrase numbers
    incorrectly. Mitigation: structured outputs from deterministic
    finance service; validate final numeric claims.
4.  **Stale German rules:** tax, work, insurance, and visa requirements
    change. Mitigation: effective-dated source registry and refresh
    process.
5.  **Overly broad product scope:** tax, banking, groceries, travel, and
    legal guidance can swamp MVP. Mitigation: start with cash-flow and
    spending.
6.  **Misleading cost metric:** local inference cost can be hidden.
    Mitigation: publish measurement assumptions and both
    marginal/allocated cost.
7.  **Privacy exposure in traces:** bank descriptions may include
    personal data. Mitigation: redact and restrict trace access.

------------------------------------------------------------------------

## 22. MVP definition of done

-   [ ] Local MiniCPM5-1B GGUF inference works with pinned
    configuration.
-   [ ] Model can call allowlisted tools using validated schemas.
-   [ ] SQL database stores seeded accounts, transactions, budgets,
    recurring expenses.
-   [ ] Deterministic daily limit, forecast, and overspending services
    exist.
-   [ ] Agent planning loop has hard token, tool-call, time, and
    external-cost limits.
-   [ ] `POST /task` accepts `budget` and returns answer plus full
    trace.
-   [ ] Trace viewer displays event timeline and usage.
-   [ ] 30 benchmark tasks are committed in repository.
-   [ ] Benchmark reports accuracy and cost per correct answer.
-   [ ] Write actions require confirmation and produce audit events.
-   [ ] Prompt injection and cross-user access tests pass.
-   [ ] All legal/tax facts carry source and effective date.
-   [ ] No real bank credentials or personal financial data appear in
    demo fixtures.

------------------------------------------------------------------------

## 23. Final recommendation

Make the first StudentWallet demo a **financial health check agent**:

User asks: "Can I afford my spending this month, and what should I
change?"

Agent workflow: 1. Retrieve balance. 2. Retrieve recent transactions. 3.
Retrieve recurring expenses and upcoming bills. 4. Retrieve category
budgets. 5. Calculate daily spending limit. 6. Forecast month-end
balance. 7. Identify top overspending categories. 8. Simulate two or
three budget adjustments. 9. Return concise recommendations with exact
euro impact. 10. Include full trace and measured budget usage.

This single workflow demonstrates function calling, multi-step planning,
deterministic calculations, SQL persistence, budget enforcement, trace
inspection, and practical student value. It is a better first milestone
than implementing many isolated finance tools.

**Build deterministic financial core first. Add 1B agent second. Add
live banking last.**

------------------------------------------------------------------------

## Sources

-   MiniCPM5-1B Agentic Tooluse GGUF model card:
    https://huggingface.co/ewin-reg/MiniCPM5-1B-Agentic-Tooluse-v3-GGUF
-   DAAD living costs and blocked-account guidance:
    https://www.daad.de/en/studying-in-germany/living-in-germany/finances/
-   Federal Ministry of Finance, 2026 tax changes:
    https://www.bundesfinanzministerium.de/Content/DE/Standardartikel/Themen/Steuern/das-aendert-sich-2026.html
-   Minijob-Zentrale, earnings threshold:
    https://www.minijob-zentrale.de/DE/die-minijobs/minijob-mit-verdienstgrenze
-   Make it in Germany, student visa and work guidance:
    https://www.make-it-in-germany.com/en/visa-recognition/visa-types/studying
-   GoCardless Bank Account Data documentation:
    https://docs.gocardless.com/docs/bank-account-data
