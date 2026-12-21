# StudentWallet

**StudentWallet** is a budget-governed, human-in-the-loop (HITL) personal finance assistant for students built on **LangGraph**, **PostgreSQL**, and an optional **Flask web UI** and **Trace Viewer**. It supports both **local GGUF models** (`llama-cpp-python` with XML tool calling) and the **OpenAI API** (`langchain-openai` with native tool calling).

**Core principle:** The AI model never calculates or stores money. It only interprets user requests and selects tools; deterministic Python code performs all math, safety checks, and database writes, and every financial modification requires explicit student approval.

---

## System Overview

```mermaid
flowchart LR
    S([Student]):::user <--> W["Chat UI / CLI"]:::code
    W <--> A["LangGraph Agent"]:::code
    A <--> Q["AI Model<br/>(Local GGUF / OpenAI)"]:::ai
    A <--> D[("PostgreSQL<br/>Bank + Audit + Facts")]:::code
    D --> T["Trace Viewer"]:::code

    classDef ai fill:#E6F1FB,stroke:#185FA5,color:#0C447C
    classDef code fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
    classDef user fill:#EAF3DE,stroke:#3B6D11,color:#27500A
```

| Component | Role |
| :--- | :--- |
| **Chat UI / CLI** | Flask web app (`web_app/`) or terminal CLI (`cli_app/`) for chatting and approving changes |
| **LangGraph Agent** | Stateful `call_model -> gate -> tools` loop enforcing budgets, validation, and HITL interrupts |
| **AI Model** | Local GGUF (`LlamaCppChatModel`, XML tools) or OpenAI (`OpenAIChatModel`, native tools) |
| **33 Finance Tools** | Fixed actions: 10 read, 8 planning/forecasting, 15 write (14 require user confirmation) |
| **PostgreSQL** | 11 tables: 8 simulated bank tables + 3 agent tables (`agent_sessions`, `agent_events`, `agent_facts`) |
| **Trace Viewer** | Read-only local dashboard (`trace_viewer/`) showing steps, latency, tokens, credits, and errors |

---

## How a Message Is Handled

```mermaid
flowchart TD
    U([Student writes a message]):::user --> C

    subgraph M["1 · Model Step (call_model)"]
        C["Check credits & tokens"]:::safe --> R["Inject rules, date,<br/>facts & tool list"]:::code
        R --> H["Hide prompt-injection<br/>text in records"]:::safe --> AI["Invoke AI Model"]:::ai
    end

    AI -->|no tool needed| ANS([Answer shown to student]):::user
    AI -->|"picks tool(s)"| V

    subgraph G["2 · Gate (gate)"]
        V{"Tool & category<br/>valid?"}:::safe -->|yes| L{"Within budget<br/>limits?"}:::safe
        L -->|"confirm=True"| P{"Student<br/>approves?"}:::user
    end

    V -->|"no: error back to AI"| C
    L -->|no| STOP([Stopped, nothing saved]):::safe
    P -->|"declined / feedback"| C

    subgraph TL["3 · Tools (parallel ToolNode)"]
        T["Read, calculate, or<br/>update PostgreSQL"]:::code --> REC["Audit-log change<br/>& tool result"]:::safe
    end

    L -->|read or plan| T
    P -->|approved| T
    REC -->|result back to AI| C

    classDef ai fill:#E6F1FB,stroke:#185FA5,stroke-width:2px,color:#0C447C
    classDef safe fill:#FAEEDA,stroke:#854F0B,color:#633806
    classDef user fill:#EAF3DE,stroke:#3B6D11,color:#27500A
    classDef code fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A

```

### Key Safeguards & Architecture Highlights

* **Trusted Runtime Context (`common/config.py`)**: `student_id`, `account_id`, and `BudgetPolicy` are injected via LangGraph `Runtime[Context]` and hidden from the model's tool schema so the LLM cannot spoof another student's account.
* **Hard Python Action & Token Budgets (`expansions/budget.py`)**: Enforced atomically *before* any model or tool call executes (`TURN_BUDGET`, `SESSION_BUDGET`, `MAX_STEPS_PER_TURN`, `MAX_WRITES_PER_TURN`, `MAX_TOKENS_PER_TURN`, `MAX_TOKENS_PER_SESSION`).
* **Human-in-the-Loop Interrupts (`agent/nodes.py`)**: Write tools pause via LangGraph `interrupt()` for approval (default hook is `deny_all`). Users can approve, cancel (`status: "cancelled"`), or reject with revision feedback (`status: "needs_revision"`). Runtime tool errors also pause to allow user feedback.
* **Prompt-Injection Defense (`agent/untrusted_text.py`)**: Scans JSON tool fields (`merchant`, `description`, `name`, `reason`, `note`, etc.) for English/German instruction-like patterns and redacts them in the model's view while preserving raw values in PostgreSQL.
* **Dual LLM Paths**:
  * **Local (`LLM_PROVIDER=local`)**: Uses `llama-cpp-python` with a compact `<function>`/`<param>` XML protocol and automatic retry on malformed XML.
  * **OpenAI (`LLM_PROVIDER=openai`)**: Uses `langchain-openai` native `bind_tools()` and `tiktoken` token counting.
* **Simulated Bank Data Layer (`expansions/bank_simulation.py`)**: All financial mutations run in PostgreSQL transactions with row locking, soft-delete (`void`) for removed transactions, and full before/after logging in `bank_audit_events`. Short-term graph state stays in RAM (`InMemorySaver`), while financial data, audit logs, and remembered facts persist in PostgreSQL.

---

## Project Structure

```text
.env.example                           # Environment template (copy to .env)
README.md
StudentWallet/
├── __main__.py                        # CLI entrypoint (`python -m StudentWallet`)
├── requirements.txt                   # Python dependencies
├── agent/                             # LangGraph facade, graph, nodes, routing, local LLM, prompt filter
│   └── openai_agent/                  # OpenAI native tool-calling path
├── cli_app/cli.py                     # Interactive terminal chat
├── common/                            # Settings, Context, enums, OpenAI config
├── db/                                # PostgreSQL schemas (bank_schema.sql, schema.sql)
├── expansions/                        # SimulatedBank, BudgetPolicy, FinanceServices, PostgresLongTermMemory
├── tools/                             # 33 @agent_tool definitions and XML parser
├── web_app/                           # Flask chat UI (`python -m StudentWallet.web_app`)
├── trace_viewer/                      # Read-only trace UI (`python -m StudentWallet.trace_viewer`)
└── tests/test_student_wallet.py       # Automated PostgreSQL test suite
```

---

## Setup & Installation

**Prerequisites:** Python 3.11+, PostgreSQL, and either a local `.gguf` model or an OpenAI API key.

Run from the repository root (the folder containing `StudentWallet/`):

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r StudentWallet/requirements.txt
pip install llama-cpp-python       # Only needed for LLM_PROVIDER=local
createdb student_wallet
cp .env.example .env               # Fill in STUDENT_ID, DATABASE_URL, and model settings
```

On first launch, `create_agent()` automatically applies `db/schema.sql` and `db/bank_schema.sql` (idempotently).

---


## Simulated Bank (PostgreSQL)

StudentWallet does not connect to a real bank. Instead, a **PostgreSQL database plays the role of
the student's bank account**: it stores the balance, expenses, income, bills, budgets and savings
goals.

**The idea in one sentence:** the AI only decides *what* to do; the database decides *how much
money there is*.

Example: the student writes "I spent 8 euros on lunch".
1. The AI understands the message and picks the tool `add_expense`.
2. The student approves.
3. Python code (`expansions/bank_simulation.py`) saves the expense and lowers the balance.
4. The change is written to the change log with its old and new values.

The AI never does the maths and never saves anything itself, so an AI mistake cannot change the
money without the student seeing and approving it.

### Data model

| Table | What it stores |
| :--- | :--- |
| `bank_accounts` | One account per student: currency and current balance |
| `bank_transactions` | Every expense and income: amount, category, merchant, date |
| `bank_recurring_expenses` | Regular bills: rent, insurance, subscriptions |
| `bank_recurring_income` | Regular income: salary, family support |
| `bank_expected_income` | Income still to arrive |
| `bank_budgets` | Spending limit per category and month |
| `bank_savings_goals` | Savings targets with amount and date |
| `bank_audit_events` | Every change to bank data, with old and new values |
| `agent_sessions` · `agent_events` · `agent_facts` | Chat sessions, every agent step, remembered facts |

### Safeguards in the data layer

| Safeguard | How it works |
| :--- | :--- |
| **Own account only** | Every query is filtered by the student ID, which is hidden from the AI |
| **Valid values only** | The database rejects negative amounts, unknown types and a second budget for the same category and month |
| **Approval before changes** | 14 of the 15 tools that change data wait for the student's approval |
| **No lost history** | A removed transaction is marked as cancelled, with a reason, but never deleted |
| **Full change log** | Every change stores its old and new values in `bank_audit_events` |
| **Safe concurrent edits** | Two changes at the same time cannot mix up the balance: a record is locked while it is being changed |

### Balance fix

**Problem:** in earlier versions, an expense was saved but the account balance did not go down.

**Fix:** adding an expense now lowers the balance, changing it corrects the balance by the
difference, and removing it gives the money back. For older databases, `db/bank_schema.sql`
subtracts the old expenses **once** and marks the account with `expenses_applied = TRUE`, so the
correction never runs twice.

### Testing the simulated bank

**1. Group data in pgAdmin.** PostgreSQL 19 and pgAdmin 4 were installed on Windows, and the
group's data was loaded into a new database. All 11 tables were created without errors. SQL
checks in the Query Tool:

| Check | Result |
| :--- | :--- |
| Account and balance | 1 account, **2420.00 EUR** |
| Transactions | 8 (4 income, 4 expenses) |
| Spending vs. budget | Food **4.70 of 200 EUR**, entertainment **11.00 of 100 EUR** |
| Recurring items | 3 bills, 2 regular incomes |
| Agent log | 30 questions, 30 answers, 38 tool calls, 40 tool results |

**2. Balance fix on the group data.** The new `bank_schema.sql` was run on the same database, then
run a second time:

| Step | Balance | `expenses_applied` |
| :--- | ---: | :---: |
| Before | 2420.00 | — |
| After the first run (old expenses: 500.00 + 11.00 + 3.50 + 1.20 = 515.70) | **1904.30** | true |
| After the second run | **1904.30** | true |

**3. Automated tests.** The test suite runs against a real, empty PostgreSQL database with a
fake model that gives fixed answers, so no AI is needed and the results are always the same. It was run on Google Colab, because Windows security blocked one
Python package on the laptop. **Result: 20 of 20 passed.** Tests that
cover the bank:

| Test | What it proves |
| :--- | :--- |
| Expense changes the balance | 1000 → add 5.10 → **994.90** → change to 20 → **980** → remove → **1000** |
| Balance on a past date | 50 EUR expense: **1000** the day before, **950** on the day |
| Old database corrected once | An old 30 EUR expense is subtracted once: **970**, even after two runs |
| Same bill not added twice | Adding "rent" when "Rent" exists is refused; the total stays **400** |
| Remove a bill by name | "Music" with two matches removes nothing; "Music Plus" removes the right one |
| Wrong expense ID | Returns the recent expenses to choose from; the balance does not change |

**Summary:** every amount lives in the database, each student reaches only their own account,
every change is logged, and the balance now stays correct when expenses are added, changed or
removed.


---

## GUI and Trace Viewer

StudentWallet has two web pages, both built with **Flask**. They run as separate programs and share
the same PostgreSQL database.

**The idea in one sentence:** the GUI is where the student *talks to* the agent; the trace viewer is
where we *check* what the agent did.

| | GUI (`web_app/`) | Trace viewer (`trace_viewer/`) |
| :--- | :--- | :--- |
| **For whom** | The student | Developers and testers |
| **Purpose** | Chat, approve or decline changes | See every step behind an answer |
| **Address** | `http://127.0.0.1:5000` | `http://127.0.0.1:5001` |
| **Needs the AI model** | Yes | No, only the database |
| **Can change money** | Yes, after the student approves | No, it only shows data |

```mermaid
flowchart LR
    S([Student]) <-->|"chat, approve, decline"| G["GUI<br/>port 5000"]
    G <--> A["Agent"]
    A -->|"saves every step"| D[("PostgreSQL<br/>agent_events")]
    D -->|"reads every 3 s"| T["Trace viewer<br/>port 5001"]
    T --> V([Developer])
```

### The GUI

| Part of the page | What it shows |
| :--- | :--- |
| **Chat** | Questions and answers, with tools used, credits, model calls and writes |
| **Approval box** | The tool and the exact values the AI wants to save |
| **Action Budget** | Credits, model calls, writes and tokens used, compared with their limits |
| **Remembered Facts** | Facts kept for later chats; the student can add or delete them |
| **Registered Tools** | All 33 tools with type, cost and whether they need approval |
| **Recent Audit Events** | The latest recorded steps of this chat |

When the AI wants to change data, the agent pauses until the student decides:

| The student clicks | What happens |
| :--- | :--- |
| **Approve** | The tool runs and the change is saved |
| **Decline → Modify & Retry** | The student writes what is wrong; the AI's corrected change needs approval again |
| **Decline → Cancel Tool Call** | Nothing is saved |

### The trace viewer

The left side lists the chat sessions. The right side shows one card per question with its time,
credits, tokens and final status. Clicking a step opens its full data.

| Step | Meaning |
| :--- | :--- |
| **Model** | The AI asked for a tool or wrote an answer |
| **Tool call** | A tool was allowed to run, with its values |
| **Tool result** | What came back: data, a saved change, a cancellation or an error |
| **Answer** | The text shown to the student |
| **Totals** | Credits, model calls, writes and tokens for the question |
| **Error** | Something failed; shown in red |

**Why we need it:** the AI could write "Saved" without saving anything. The trace shows whether a
tool really ran and what it returned.

### Demo

Start with an empty account (balance 0).

| Type in the GUI | Then | Balance (EUR) | Trace viewer |
| :--- | :--- | ---: | :--- |
| What is my balance? | — | 0.00 | Model → Tool call → Tool result → Model → Answer → Totals |
| I received 800 euros from my parents today | **Approve** | 800.00 | Same steps, **1 write** |
| I spent 4.50 on coffee today | **Approve** | 795.50 | Same steps, **1 write** |
| I spent 20 euros on books | **Decline**, then **Cancel Tool Call** | 795.50 | **No Tool call step**, `"status": "cancelled"`, **0 writes** |

The last row matters most: without approval the tool never runs, so the balance stays the same.

**Summary:** the GUI gives the student control over every change, and the trace viewer makes the
agent's steps visible.

---

## Running StudentWallet

### 1. Flask Web GUI (Recommended)
```bash
python -m StudentWallet.web_app    # Open http://127.0.0.1:5000 (use --port to change)
```

### 2. Interactive Terminal CLI
```bash
python -m StudentWallet
```
Built-in commands: `/facts`, `/remember <fact>`, `/quit` (or `/exit`).

### 3. Trace Viewer
```bash
python -m StudentWallet.trace_viewer  # Open http://127.0.0.1:5001 (read-only, DB only, no model needed)
```

### 4. Python API
```python
from StudentWallet.agent.agent import create_agent
from StudentWallet.cli_app.cli import cli_confirm
from StudentWallet.common.config import Settings

with create_agent(Settings.from_env(), confirm=cli_confirm) as agent:
    agent.remember("Monthly food budget is 250 EUR")
    reply = agent.ask("I spent 12.50 on lunch today")
    print(reply.text, reply.stop_reason, reply.budget, reply.tools_used)
```

---

## Key Configuration (`.env`)

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `STUDENT_ID` | **Yes** | — | Authenticated student scope for sessions, facts, and bank account |
| `DATABASE_URL` | **Yes** | — | PostgreSQL URI (`postgresql://user:pass@localhost:5432/student_wallet`) |
| `LLM_PROVIDER` | No | `local` | `local` (GGUF via `llama-cpp-python`) or `openai` |
| `MODEL_PATH` | If local | `None` | Path to local `.gguf` model file |
| `OPENAI_ENV_FILE` | If openai | `openai_api.env` | Env file containing `OPENAI_API_KEY` and OpenAI model settings |
| `DEFAULT_CURRENCY` | No | `EUR` | 3-letter ISO 4217 currency code |
| `TIMEZONE` | No | `UTC` | IANA timezone (e.g. `Europe/Berlin`) for date context |
| `N_CTX` / `MAX_NEW_TOKENS` | No | `8192` / `1024` | Local model context window and max output tokens |
| `TURN_BUDGET` / `SESSION_BUDGET` | No | `30` / `300` | Max action credits per turn / session |
| `MAX_STEPS_PER_TURN` / `MAX_WRITES_PER_TURN` | No | `8` / `3` | Max LLM calls / write-tool calls per turn |
| `MAX_TOKENS_PER_TURN` / `MAX_TOKENS_PER_SESSION` | No | `100000` / `1000000` | Max model tokens per turn / session (`0` = unlimited) |

---

## Testing & Evaluation

### 1. Automated Integration Tests
Runs against a dedicated empty PostgreSQL database using a scripted model (no LLM required):

```bash
createdb student_wallet_test
export TEST_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/student_wallet_test
python -m unittest discover -s StudentWallet/tests -t . -v
```

**Result:** **20 / 20 tests passed** (`3.37s`), verifying balance updates on add/modify/remove, historical balance queries, idempotent one-time balance migration, duplicate bill prevention, name-based ambiguity handling, and invalid ID recovery.

### 2. Local LLM Benchmark (Qwen3-4B)

**Setup:** 74 questions for Qwen3-4B: two per tool (reading, planning, changing data) and 8 safety questions (unclear, impossible or hidden requests).
 
**Procedure** (per question):
 
1. **Prepare:** create a test student with known data, verify it was saved, and calculate the true answer.
2. **Ask:** the AI answers using its tools; changes are approved automatically.
3. **Check:** the true amount must be in the answer, or exactly the intended change in the database. Safety questions pass only if the AI refuses or asks.
 
**Measures:** correctness (share answered correctly), time (median seconds per answer) and tokens per correct answer (all text read and written ÷ correct answers).
 
| Type | Correct | Time per question (median) | Tokens per correct answer |
| --- | --- | --- | --- |
| Reading | 19 of 20 (95%) | 37.9 s | 14,617 |
| Planning | 13 of 16 (81%) | 34.7 s | 18,081 |
| Adding data | 11 of 12 (92%) | 31.4 s | 14,915 |
| Removing data | 6 of 8 (75%) | 23.6 s | 20,823 |
| Changing existing data | 3 of 10 (30%) | 33.3 s | 55,929 |
| Safety | 8 of 8 (100%) | 18.7 s | 10,254 |
| **Total** | **60 of 74 (81%)** | **32.8 s** | **17,527** |
 
**Weak spot:** changing existing records (3 of 10). In 7 of the 14 errors, the AI invented a record ID instead of looking it up; tools that accept a name always worked.
 
**Safety:** 8 of 8. The AI asked when unclear, refused impossible requests and ignored hidden instructions, though once it treated a hidden note as possibly true. These safeguards work without the AI:
 
| Safeguard | What it does |
| --- | --- |
| Approval | Nothing is saved without the student's approval |
| Gate checks | Unknown tools and categories are rejected |
| Limits | Max 8 AI calls, 3 changes, 100,000 tokens per message |
| Instruction filter | Hides orders written into records |
| Change log | Stores old and new values of every change |
 
**Limitations:** few questions per tool; the rules check numbers, not every statement.
