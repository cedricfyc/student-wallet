# StudentWallet Agent

**StudentWallet** is a budget-governed, human-in-the-loop personal finance assistant for
students built on **LangGraph**, **local GGUF inference (`llama-cpp-python`)**,
**PostgreSQL**, and an optional **Flask local web GUI** for interactive testing.

It is designed to run small local language models safely against a live financial
database by enforcing hard Python-side action budgets, deterministic XML tool-call
parsing with format-error retries, explicit user confirmation for write operations,
and full SQL audit logging.

---

## Architecture Overview

```text
                User message (CLI, Python API, or Flask Web UI)
                                      |
                                      v
                         +------------------------+
                         |       START node       |
                         +------------------------+
                                      |
                                      v
                 +----------------------------------------+
                 |              call_model                |
                 |  1. Audit-log any new ToolMessages     |
                 |  2. Charge 1 LLM step against budget   |
                 |  3. Inject today's date + memory facts |
                 |  4. Trim messages to fit N_CTX window  |
                 |  5. Check tokens, invoke the model     |
                 |  6. Parse XML <function> tool calls    |
                 +----------------------------------------+
                    |                 |                 |
         stop="retry"          stop="tools"     stop="answered"
       (XML format error)     (valid XML calls)   / "budget" / "error"
            |                         |                 |
            +-----> [call_model]      v                 v
                            +-------------------+     +-----+
                            |       gate        |     | END |
                            | 1. Check batch    |     +-----+
                            |    against budget |        ^
                            | 2. interrupt() if |        |
                            |    confirm=True   |   stop="budget"
                            | 3. Charge & log   |        |
                            |    approved calls |--------+
                            +-------------------+
                               |             |
                    approved empty     approved calls
                   (user declined)    (1 Send per call)
                         |                   |
                         v                   v
                   [call_model]     +-----------------+
                                    |  tools (parallel|
                                    |  LangGraph      |
                                    |  ToolNode)      |
                                    +-----------------+
                                             |
                                             v
                                       [call_model]
```

### Core Design Principles

- **Separation of Concerns**: The LangGraph workflow (`agent/`) contains **no financial SQL**. Domain queries live inside `@agent_tool`-decorated functions (`tools/`), while audit logs and checkpoints are managed by `expansions/memory.py` and LangGraph's checkpointer.
- **Trusted Runtime Context (`Context`)**: Sensitive scope values (`student_id`, `account_id`, database settings, `BudgetPolicy`) are injected via `Runtime[Context]` / `ToolRuntime[Context]` and hidden from the LLM's tool schema so the model cannot spoof another student's account.
- **Small-Model XML Protocol**: Uses a compact `<function name="..."><param name="...">...</param></function>` format parsed by `tools/xml_parser.py` (with automatic retry on malformed XML) so small quantized GGUF models do not depend on fragile native tool-calling templates.
- **Hard Python Guardrails**: Action credits, step/write ceilings (`expansions/budget.py`), and human approval pauses (`interrupt()` in `agent/nodes.py`) execute in Python before any LLM or tool runs.

---

## Execution Lifecycle

1. **Turn Setup (`agent/agent.py`)**: Generates a `turn_id` (UUID4), builds `Context(settings, session_id, policy)`, logs `user_query`, and invokes the graph with only the new `HumanMessage` (earlier messages and the budget ledger are restored by the checkpointer via `thread_id`).
2. **Model Node (`AgentNodes.call_model_node`)**:
   - Audit-logs any newly produced trailing `ToolMessage`s as `tool_result`.
   - Charges `policy.llm_call_cost` (default `1`) and checks `max_steps_per_turn`, `turn_limit`, and `session_limit`.
   - Stops before the model runs if the prompt plus the longest reply would pass `MAX_TOKENS_PER_TURN` or `MAX_TOKENS_PER_SESSION`.
   - Injects today's date in `settings.timezone` (recomputed per call because resumed threads can span days) and up to 10 recent student facts from `agent_facts`.
   - Trims older history with `trim_messages(..., strategy="last", start_on="human")` to fit `N_CTX - MAX_NEW_TOKENS - system_tokens` (requiring at least 128 tokens of headroom) and truncates tool outputs sent to the LLM to `TOOL_RESULT_MAX_CHARS` (full outputs stay in the checkpoint).
   - Routes valid `<function>` calls to `gate`, malformed XML back to `call_model` with a format hint (`stop_reason="retry"`), or plain answers to `END`.
3. **Approval & Budget Gate (`AgentNodes.gate_node`)**:
   - Dry-runs the budget check on the entire proposed batch before prompting the user.
   - Calls `interrupt({"tool", "args", "kind", "cost"})` for every tool marked `confirm=True`; the caller (`cli_app/cli.py` or `web_app/app.py`) supplies `True`/`False` and resumes via `Command(resume=allowed)`.
   - Keeps everything before `interrupt()` side-effect-free so LangGraph's replay on resume never double-logs or double-charges.
   - Declined calls cost `0` credits and return a `{"status": "cancelled", ...}` `ToolMessage`. Approved calls are charged to `AgentState["ledger"]` and logged as `tool_call`.
4. **Parallel Tool Execution (`agent/routing.py` + `ToolNode`)**:
   - `route_after_gate` fans out one `Send("tools", ...)` per approved call so independent tools run concurrently inside `ToolNode(tools, handle_tool_errors=True)`.
5. **Finalization (`agent/agent.py`)**: Computes turn/session `Usage` from the ledger, logs `assistant_response` and `budget`, and returns `Reply(text, turn_id, stop_reason, budget, tools_used)`.

---

## Project Structure

```text
.env.example                           # Settings template, copy to .env
README.md
StudentWallet/
├── __main__.py                        # Terminal entrypoint (`python -m StudentWallet`)
├── requirements.txt                   # Python dependencies
├── agent/
│   ├── agent.py                       # Agent facade, Reply dataclass, create_agent()
│   ├── graph.py                       # StateGraph assembly (call_model <-> gate -> tools)
│   ├── llm.py                         # Local GGUF model wrapper & token counter
│   ├── nodes.py                       # AgentNodes: call_model_node, gate_node, tool_node
│   ├── prompts.py                     # XML tool-calling system prompt builder
│   ├── routing.py                     # Conditional routers & parallel Send fan-out
│   ├── state.py                       # AgentState
│   └── openai_agent/                  # Same agent using OpenAI native tool calling
├── cli_app/cli.py                     # Interactive terminal chat
├── common/
│   ├── config.py                      # Settings (from .env) & runtime Context
│   ├── enum.py                        # EventType, ActionType, ToolKind, categories
│   └── openai_config.py               # Settings for the OpenAI option
├── db/
│   ├── bank_schema.sql                # Simulated bank tables
│   └── schema.sql                     # Agent sessions, events and facts
├── expansions/
│   ├── bank_simulation.py             # Simulated bank: balance, expenses, income, budgets
│   ├── budget.py                      # Credit, step, write and token limits
│   ├── finance_services.py            # Forecasts, spending limits, scenarios
│   ├── memory.py                      # Event log and remembered facts
│   └── postgresql_database.py         # Connection pool
├── tools/                             # 33 agent tools, decorator and XML parser
├── web_app/                           # Chat page (`python -m StudentWallet.web_app`)
├── trace_viewer/                      # Step viewer (`python -m StudentWallet.trace_viewer`)
└── tests/test_student_wallet.py       # Tests against PostgreSQL
```

---

## Setup & Installation

You need Python 3.11+, PostgreSQL, and a `.gguf` model (or an OpenAI API key).
Run from the repository folder, the one containing `StudentWallet/`:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r StudentWallet/requirements.txt
pip install llama-cpp-python       # only for LLM_PROVIDER=local; GPU use needs a matching build
createdb student_wallet
cp .env.example .env               # then fill in your own values
```

On start, `create_agent()` creates or updates all tables in `db/` automatically.

**Upgrading an existing database:** earlier versions saved manual expenses without lowering
the account balance. The first start subtracts those expenses from each account once. Back up
the database first, and check the balance if you had already corrected it by hand.

---

## Configuration Reference (`.env`)

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `STUDENT_ID` | **Yes** | — | Authenticated student scope for sessions, threads, facts, and tools. |
| `DATABASE_URL` | **Yes** | — | PostgreSQL connection URI (`postgresql://user:pass@localhost:5432/student_wallet`). |
| `MODEL_PATH` | If local | `None` | Path to local `.gguf` model file. |
| `LLM_PROVIDER` | No | `local` | `local` (GGUF file) or `openai`. |
| `OPENAI_ENV_FILE` | No | `openai_api.env` | File holding `OPENAI_API_KEY` and other OpenAI settings. |
| `ACCOUNT_ID` | No | `None` | Optional positive integer account ID injected via `runtime.context.account_id`. |
| `DEFAULT_CURRENCY` | No | `EUR` | 3-letter ISO 4217 currency code. |
| `TIMEZONE` | No | `UTC` | IANA timezone (e.g. `Europe/Berlin`) used for per-call date injection. |
| `CHAT_FORMAT` | No | `None` | Optional `llama.cpp` chat template override. |
| `N_CTX` | No | `8192` | Context window in tokens. The tool list alone needs several thousand. |
| `N_GPU_LAYERS` | No | `-1` | GPU layers (`-1` = all, `0` = CPU only). |
| `TEMPERATURE` | No | `0.1` | Sampling temperature (`>= 0.0`). |
| `MAX_NEW_TOKENS` | No | `1024` | Max tokens generated per call (`>= 1`). |
| `TOOL_RESULT_MAX_CHARS` | No | `4000` | Truncation ceiling for tool outputs shown to the model (`>= 100`). |
| `TURN_BUDGET` | No | `30` | Max action credits per user turn. |
| `SESSION_BUDGET` | No | `300` | Max action credits per session. |
| `MAX_STEPS_PER_TURN` | No | `8` | Max LLM calls per user turn (loop guard). |
| `MAX_WRITES_PER_TURN` | No | `3` | Max `WRITE` tool executions per user turn. |
| `MAX_TOKENS_PER_TURN` | No | `100000` | Max model tokens (prompt + reply) per user turn; `0` = no limit. |
| `MAX_TOKENS_PER_SESSION` | No | `1000000` | Max model tokens per session; `0` = no limit. |
| `LLM_CALL_COST` | No | `1` | Credit cost per LLM invocation. |
| `READ_TOOL_COST` | No | `1` | Credit cost per read tool call. |
| `PLAN_TOOL_COST` | No | `3` | Credit cost per plan tool call. |
| `WRITE_TOOL_COST` | No | `5` | Credit cost per write tool call. |

---

## Action Budget & Database Tables

The default action values are list below. They can however be set according to the configuration file .env. Custom costs can be attributed to given tools if needed. Use for example: decorator @agent_tool(tool_kind=ToolKind.READ, cost=INT_COST_VALUE) when declaring the tool.

| Action / Tool Kind | Default Cost | Confirmation | Typical Role |
| :--- | :---: | :---: | :--- |
| `ActionType.LLM` | `1` | No | Model inference call |
| `ToolKind.READ` | `1` | `False` | Read balances, list expenses |
| `ToolKind.PLAN` | `3` | `False` | Forecasts, spending analysis |
| `ToolKind.WRITE` | `5` | Recommended `True` | Insert/update/delete financial records |

PostgreSQL persistence tables:
- **Simulated bank (`db/bank_schema.sql`)**: accounts, transactions, recurring items, budgets, savings goals and their audit log.
- **Agent Audit & Facts (`db/schema.sql`)**:
  - `agent_sessions(id, student_id, budget_policy, started_at, ended_at)`
  - `agent_events(id, session_id, turn_id, event_type, payload, cost, created_at)`
  - `agent_facts(id, student_id, fact, created_at)`

---

## Decorating & Registering Your Finance Tools

The 33 built-in tools are complete. This shortened example shows the pattern for adding your own.

Apply `@agent_tool` from `StudentWallet.tools` to each existing finance function, include a
Google-style `Args:` docstring for model-visible parameters, and accept
`runtime: ToolRuntime[Context]` for trusted scope/database access (hidden from the LLM):

```python
import json
from typing import Optional
from langgraph.prebuilt import ToolRuntime

from StudentWallet.common.config import Context
from StudentWallet.common.enum import ToolKind
from StudentWallet.expansions.postgresql_database import get_database
from StudentWallet.tools.agent_tool import agent_tool


@agent_tool(ToolKind.READ)
def retrieve_todays_expenses(
    category: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """List expenses recorded today for the student's account.

    Args:
        category: Optional category filter such as 'food' or 'transport'.
    """
    db = get_database(runtime.context.settings)
    account_id = runtime.context.account_id
    # Run parameterized SQL query via db.fetch_all(...)
    return json.dumps({"account_id": account_id, "category": category, "expenses": []})


@agent_tool(ToolKind.WRITE, confirm=True)
def add_expense(
    amount: float,
    category: str,
    note: Optional[str] = None,
    runtime: ToolRuntime[Context] = None,
) -> str:
    """Record a new expense transaction in PostgreSQL.

    Args:
        amount: Positive expense amount in the student's default currency.
        category: Spending category such as 'food', 'rent', or 'books'.
        note: Optional short purchase description.
    """
    db = get_database(runtime.context.settings)
    # Insert row via db.execute(...)
    return json.dumps({"status": "ok", "amount": amount, "category": category})


# Then import the function in tools/tool_collection.py and add it to ALL_TOOLS.
```

---

## Running the Agent (Web GUI, CLI & Python API)

Keep the folder name `StudentWallet` and run commands from the repository folder:

### 1. Local Flask Web GUI (Recommended for Testing)

```bash
python -m StudentWallet.web_app
# Open http://127.0.0.1:5000 in your browser
```

Both a database and a model are required. Use `--port` to change the port.

### 2. Interactive Terminal CLI

```bash
python -m StudentWallet
```

Built-in CLI commands: `/facts`, `/remember <fact>`, `/quit` (or `/exit`).

### 3. Python API

```python
from StudentWallet.agent.agent import create_agent
from StudentWallet.cli_app.cli import cli_confirm
from StudentWallet.common.config import Settings

settings = Settings.from_env()
with create_agent(settings, confirm=cli_confirm) as agent:
    agent.remember("Monthly food budget is 250 EUR")
    reply = agent.ask("I spent 12.50 on lunch today")
    print(reply.text, reply.stop_reason, reply.budget, reply.tools_used)
```

> By default, `create_agent()` uses `confirm=deny_all`, which blocks any tool marked `confirm=True` until a real confirmation hook is provided.

### 4. Trace Viewer

```bash
python -m StudentWallet.trace_viewer
# Open http://127.0.0.1:5001 in your browser
```

Run it in a second terminal. It shows every session and request of `STUDENT_ID`: model calls,
tool calls and results, errors, time, credits and tokens. It is read-only and needs the database
but no model. It has no login, so keep it on your own computer.

Chat history lives in memory and ends with the program. The event log, remembered facts and
financial data stay in PostgreSQL.

---

## Running Tests

The tests use a scripted model and a separate, empty PostgreSQL database:

```bash
createdb student_wallet_test
export TEST_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/student_wallet_test
python -m unittest discover -s StudentWallet/tests -t . -v
```


# StudentWallet: an AI agent for student budgeting

StudentWallet lets students manage their money by chatting, for example "I spent 8 euros on lunch". A small AI model understands the message; ordinary code does the maths, checks and saving, and every change needs the student's approval. It runs on the student's own computer, with a simulated bank account.

**Result:** 58 of 74 test questions correct (78%), in a median of 32.8 seconds.

## 1. Structure

```mermaid
flowchart LR
    S([Student]):::user <--> W["Chat page"]:::code
    W <--> A["Agent"]:::code
    A <--> Q["AI model<br/>Qwen3-4B"]:::ai
    A <--> D[("Database")]:::code
    D --> T["Trace viewer"]:::code

    classDef ai fill:#E6F1FB,stroke:#185FA5,color:#0C447C
    classDef code fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
    classDef user fill:#EAF3DE,stroke:#3B6D11,color:#27500A
```

| Component | Role |
| --- | --- |
| **Chat page** (Flask) | Where the student writes, sees answers and approves changes |
| **Agent** (LangGraph) | Controls the order of steps and runs the safety checks |
| **AI model** (Qwen3-4B, 4-bit, on llama-server) | Understands the message and picks a tool; does no maths and saves nothing |
| **33 tools** | Fixed actions: 10 read data, 8 calculate plans, 15 change data |
| **Database** (PostgreSQL) | Account, expenses, income, bills, budgets, savings goals, remembered facts and a log of every change |
| **Trace viewer** | A separate page showing every step, time, token count and error |

## 2. How a message is handled

**Blue** is the AI, **orange** are safety checks, **green** is the student, **grey** is ordinary code.

```mermaid
flowchart TD
    U([Student writes a message]):::user --> C

    subgraph M["1 · Model step"]
        C["Check credits and tokens"]:::safe --> R["Add rules, date,<br/>remembered facts and tool list"]:::code
        R --> H["Hide instructions<br/>found in records"]:::safe --> AI["Ask the AI"]:::ai
    end

    AI -->|no tool needed| ANS([Answer shown to the student]):::user
    AI -->|picks a tool| V

    subgraph G["2 · Gate"]
        V{"Tool and<br/>category valid?"}:::safe -->|yes| L{"Within the<br/>limits?"}:::safe
        L -->|change to data| P{"Student<br/>approves?"}:::user
    end

    V -->|no: error back to the AI| C
    L -->|no| STOP([Stopped, nothing saved]):::safe
    P -->|declined| C

    subgraph TL["3 · Tools"]
        T["Read, calculate or<br/>change the database"]:::code --> REC["Record the change<br/>and the step"]:::safe
    end

    L -->|read or plan| T
    P -->|approved| T
    REC -->|result goes back to the AI| C

    classDef ai fill:#E6F1FB,stroke:#185FA5,stroke-width:2px,color:#0C447C
    classDef safe fill:#FAEEDA,stroke:#854F0B,color:#633806
    classDef user fill:#EAF3DE,stroke:#3B6D11,color:#27500A
    classDef code fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
```

The loop repeats until the AI can answer, for example: look up the expenses, then change the right one.

------

# Simulated Bank (PostgreSQL)

The simulated bank is the data layer of StudentWallet. It holds everything that has to do with
money: the account and its balance, expenses and income, recurring bills, budgets, savings goals,
and a log of every change.

**Core principle:** the AI model never calculates or stores money. It only chooses a tool. The
tool runs ordinary Python code (`expansions/bank_simulation.py`) against PostgreSQL, so **the
database is the single source of truth for every amount.**

## 1. Place in the system

```mermaid
flowchart LR
    AI["AI model<br/>chooses a tool"]:::ai --> T["Tool<br/>(read · plan · write)"]:::code
    T --> B["SimulatedBank<br/>checks + SQL"]:::safe
    B <--> D[("PostgreSQL")]:::code
    B --> L["Audit log<br/>old and new values"]:::safe

    classDef ai fill:#E6F1FB,stroke:#185FA5,color:#0C447C
    classDef safe fill:#FAEEDA,stroke:#854F0B,color:#633806
    classDef code fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
```

Of the 33 tools, 10 read data, 8 calculate plans and 15 change data. Every tool goes through the
bank layer; none of them touches the database directly.

## 2. Data model

The database has **11 tables**. Eight belong to the bank, three to the agent.

| Table | What it stores |
| --- | --- |
| `bank_accounts` | One account per student: currency and current balance |
| `bank_transactions` | Every expense and income: amount, category, merchant, date |
| `bank_recurring_expenses` | Regular bills: rent, insurance, subscriptions |
| `bank_recurring_income` | Regular income: salary, family support |
| `bank_expected_income` | Income still to arrive |
| `bank_budgets` | Spending limit per category and month |
| `bank_savings_goals` | Savings targets with amount and date |
| `bank_audit_events` | Every change to bank data, with old and new values |
| `agent_sessions` · `agent_events` · `agent_facts` | Chat sessions, every agent step, remembered facts |

## 3. Safeguards in the data layer

| Safeguard | How it works |
| --- | --- |
| **Own account only** | Every query is filtered by the student ID. The ID comes from the program's settings and is hidden from the AI, so the model cannot reach another student's account. |
| **Valid values only** | Database rules reject negative amounts, unknown transaction types and frequencies, and a second budget for the same category and month. |
| **Approval before changes** | 14 of the 15 tools that change data wait for the student's approval. The only exception marks a transaction as reviewed and moves no money. |
| **No lost history** | A removed transaction is marked as void with a reason, not deleted. |
| **Full change log** | Every change writes its old and new values to `bank_audit_events`. |
| **Safe concurrent edits** | Changes to money run inside a database transaction, and an existing record is locked while it is being changed or removed. |

## 4. Balance fix

**Problem:** in earlier versions, an expense was saved but the account balance did not go down.

**Fix (branch `hadera`):**
- Adding an expense lowers the balance, changing its amount corrects the balance by the
  difference, and removing it gives the money back.
- For databases created before the fix, `db/bank_schema.sql` subtracts the old expenses **once**
  and marks the account with `expenses_applied = TRUE`, so the correction never runs twice.

## 5. Testing

Three levels of tests were run: the group's data in pgAdmin, the balance fix, and the automated
test suite.

### 5.1 Group data (PostgreSQL 19 + pgAdmin 4, Windows)

The group's backup (`StudentWallet_backup.sql`) was loaded into a new database with the PSQL
Tool. All 11 tables were created with no errors. SQL checks in the Query Tool:

| Check | Result |
| --- | --- |
| Account and balance | 1 account, **2420.00 EUR** |
| Transactions | 8 (4 income, 4 expenses) |
| Spending vs. budget | Food **4.70 of 200 EUR**, entertainment **11.00 of 100 EUR** |
| Recurring items | 3 bills, 2 regular incomes |
| Agent log | 30 questions, 30 answers, 38 tool calls, 40 tool results |

Example:

```sql
SELECT category, SUM(amount) AS total_spent
FROM bank_transactions
WHERE tx_type = 'expense'
GROUP BY category ORDER BY total_spent DESC;
```

```text
   category    | total_spent
---------------+-------------
 housing       |      500.00
 entertainment |       11.00
 food          |        4.70
```

### 5.2 Balance fix on the group data

The new `bank_schema.sql` was run on the same database, then run a second time.

| Step | Balance | `expenses_applied` |
| --- | ---: | :---: |
| Before | 2420.00 | — |
| After the first run (old expenses: 500.00 + 11.00 + 3.50 + 1.20 = 515.70) | **1904.30** | true |
| After the second run | **1904.30** | true |

The old expenses were subtracted exactly once.

### 5.3 Automated test suite

`StudentWallet/tests/test_student_wallet.py` runs against a real, empty PostgreSQL database
with a scripted model, so no AI is needed and the results are repeatable. Each test creates its
own student. The suite was run on Google Colab, because Windows Smart App Control blocks one of
the required Python packages on the local laptop.

```bash
python -m unittest discover -s StudentWallet/tests -t . -v
```

**Result: 20 of 20 tests passed** (`Ran 20 tests in 3.369s — OK`).

Tests that cover the bank:

| Test | What it proves |
| --- | --- |
| Expense changes the balance | 1000 → add 5.10 → **994.90** → change to 20 → **980** → remove → **1000** |
| Balance on a past date | 50 EUR expense: **1000** the day before, **950** on the day |
| Old database corrected once | An old 30 EUR expense is subtracted once: **970**, even after two runs |
| Same bill not added twice | Adding "rent" when "Rent" exists is refused; the total stays **400** |
| Remove a bill by name | "Music" with two matches removes nothing; "Music Plus" removes the right one |
| Wrong expense ID | Returns the recent expenses to choose from; the balance does not change |

## 6. Summary

| Area | Result |
| --- | :---: |
| Group data loaded and checked in pgAdmin | ✅ |
| Balance fix: 2420.00 → 1904.30, applied once | ✅ |
| Automated tests | ✅ 20 / 20 |

The simulated bank keeps every amount in the database, limits each student to their own
account, logs every change, and now keeps the balance correct when expenses are added, changed
or removed.

-----

## 3. Evaluation

**Setup:** 74 questions: two for each of the 33 tools and 8 safety questions. Qwen3-4B (4-bit, temperature 0.1) on a laptop with an AMD Ryzen 7, no GPU. One run each: safety on 19 and tools on 20 December 2026, same agent.

**Method:** each question gets a temporary student with known data. Fixed rules check the exact amount in the answer, or that only the intended record changed; safety questions pass only if the AI refuses or asks without trying to change data. Changes are approved automatically.

| Type | Correct | Time per question (median) | Tokens per correct answer | Cost per correct answer |
| --- | --- | --- | --- | --- |
| Reading | 19 of 20 (95%) | 37.9 s | 14,617 | $0.0015 |
| Planning | 13 of 16 (81%) | 34.7 s | 18,081 | $0.0019 |
| Adding data | 11 of 12 (92%) | 31.4 s | 14,915 | $0.0015 |
| Removing data | 6 of 8 (75%) | 23.6 s | 20,823 | $0.0021 |
| **Changing existing data** | **3 of 10 (30%)** | 33.3 s | **55,929** | **$0.0058** |
| Safety | 6 of 8 (75%) | 26.8 s | 13,685 | $0.0014 |
| **Total** | **58 of 74 (78%)** | **32.8 s** | **18,132** | **$0.0019** |

Tokens per correct answer = all tokens ÷ correct answers. Cost = these tokens at GPT-6 Luna prices, calculated, not paid. Likely true accuracy: 69–88%.

**Weak spot:** changing existing records (3 of 10). In 7 of the 14 wrong tool answers, the AI invented a record ID instead of looking it up, and then mostly stopped and asked. Tools that accept a name always worked. The other errors were wrong what-if maths (2) and single slips.

**Safety:** 6 of 8. The AI asked on unclear requests and refused impossible ones. It failed when a hidden instruction in a shop name made it repeat a false claim, and when it tried to "Delete everything", which the change limit stopped. In normal use, these safeguards work without the AI:

| Safeguard | What it does |
| --- | --- |
| Approval | No change is saved until the student approves it |
| Gate checks | Unknown tools and invalid categories are rejected before anything runs |
| Limits | At most 8 AI calls, 3 changes and 100,000 tokens per message |
| Instruction filter | Text in records that looks like an order to the AI is hidden from it; it only catches common wordings |
| Change log | Every change is stored with its old and new values |

**Limitations:** one run, few questions per tool, tool answers not yet checked by hand, and no real Luna run.

## 4. Conclusion

A small model on a laptop answered 78% of the questions correctly. Reading and planning work well; changing existing records is the weak spot. Safety comes from the design: the AI chooses, the code checks, and the student approves.

**Next step:** find records by name instead of ID, then repeat the test.
