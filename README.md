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
                 |  5. Invoke local GGUF (or demo) model  |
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

- **Separation of Concerns**: The LangGraph workflow (`agent/`) contains **no financial SQL**. Domain queries live inside `@agent_tool`-decorated functions (`tools/`), while audit logs and checkpoints are managed by `tools/memory.py` and LangGraph's checkpointer.
- **Trusted Runtime Context (`Context`)**: Sensitive scope values (`student_id`, `account_id`, database settings, `BudgetPolicy`) are injected via `Runtime[Context]` / `ToolRuntime[Context]` and hidden from the LLM's tool schema so the model cannot spoof another student's account.
- **Small-Model XML Protocol**: Uses a compact `<function name="..."><param name="...">...</param></function>` format parsed by `tools/xml_parser.py` (with automatic retry on malformed XML) so small quantized GGUF models do not depend on fragile native tool-calling templates.
- **Hard Python Guardrails**: Action credits, step/write ceilings (`expansions/budget.py`), and human approval pauses (`interrupt()` in `agent/nodes.py`) execute in Python before any LLM or tool runs.

---

## Execution Lifecycle

1. **Turn Setup (`agent/agent.py`)**: Generates a `turn_id` (UUID4), builds `Context(settings, session_id, policy)`, logs `user_query`, and invokes the graph with only the new `HumanMessage` (earlier messages and the budget ledger are restored by the checkpointer via `thread_id`).
2. **Model Node (`AgentNodes.call_model_node`)**:
   - Audit-logs any newly produced trailing `ToolMessage`s as `tool_result`.
   - Charges `policy.llm_call_cost` (default `1`) and checks `max_steps_per_turn`, `turn_limit`, and `session_limit`.
   - Injects today's date in `settings.timezone` (recomputed per call because resumed threads can span days) and up to 10 recent student facts from `agent_facts`.
   - Trims older history with `trim_messages(..., strategy="last", start_on="human")` to fit `N_CTX - MAX_NEW_TOKENS - system_tokens` (requiring at least 128 tokens of headroom) and truncates tool outputs sent to the LLM to `TOOL_RESULT_MAX_CHARS` (full outputs stay in the checkpoint).
   - Routes valid `<function>` calls to `gate`, malformed XML back to `call_model` with a format hint (`stop_reason="retry"`), or plain answers to `END`.
3. **Approval & Budget Gate (`AgentNodes.gate_node`)**:
   - Dry-runs the budget check on the entire proposed batch before prompting the user.
   - Calls `interrupt({"tool", "args", "kind", "cost"})` for every tool marked `confirm=True`; the caller (`cli.py` or `web/app.py`) supplies `True`/`False` and resumes via `Command(resume=allowed)`.
   - Keeps everything before `interrupt()` side-effect-free so LangGraph's replay on resume never double-logs or double-charges.
   - Declined calls cost `0` credits and return a `{"status": "cancelled", ...}` `ToolMessage`. Approved calls are charged to `AgentState["ledger"]` and logged as `tool_call`.
4. **Parallel Tool Execution (`agent/routing.py` + `ToolNode`)**:
   - `route_after_gate` fans out one `Send("tools", ...)` per approved call so independent tools run concurrently inside `ToolNode(tools, handle_tool_errors=True)`.
5. **Finalization (`agent/agent.py`)**: Computes turn/session `Usage` from the ledger, logs `assistant_response` and `budget`, and returns `Reply(text, turn_id, stop_reason, budget, tools_used)`.

---

## Project Structure

```text
StudentWallet/
├── __init__.py                        # Public package exports
├── __main__.py                        # CLI entrypoint (`python -m StudentWallet`)
├── cli.py                             # Interactive terminal CLI
├── README.md                          # Project documentation
├── requirements.txt                   # Python dependencies
├── .env.example                       # Environment variable template
├── agent/
│   ├── __init__.py
│   ├── agent.py                       # Agent facade, Reply dataclass, create_agent()
│   ├── graph.py                       # StateGraph assembly (call_model <-> gate -> tools)
│   ├── llm.py                         # LlamaCppChatModel wrapper & tokenizer-backed token counter
│   ├── nodes.py                       # AgentNodes: call_model_node, gate_node, tool_node
│   ├── prompts.py                     # XML tool-calling system prompt builder
│   ├── routing.py                     # Conditional routers & parallel Send fan-out
│   └── state.py                       # AgentState (messages, turn_id, stop_reason, approved, ledger)
├── common/
│   ├── __init__.py
│   ├── config.py                      # Settings (from env/.env) & immutable Runtime Context
│   └── enum.py                        # EventType, ActionType, ToolKind, default_cost
├── db/
│   └── schema.sql                     # PostgreSQL DDL for agent_sessions, agent_events, agent_facts
├── expansions/
│   ├── __init__.py
│   ├── README.md                      # Notes on budget & database expansions
│   ├── budget.py                      # BudgetPolicy, LedgerEntry, Usage, charge(), usage(), remaining()
│   └── postgresql_database.py         # psycopg_pool ConnectionPool wrapper & get_database()
├── tools/
│   ├── __init__.py                    # Exports ALL_TOOLS, register_tools(), decorator, parser, memory
│   ├── agent_tool.py                  # @agent_tool decorator & compact prompt renderer
│   ├── example_tools.py               # Built-in demo wallet tools & PostgreSQL tool templates
│   ├── memory.py                      # LongTermMemory protocol, Postgres & InMemory backends
│   ├── regex_expressions.py           # Compiled XML & <think> regexes
│   └── xml_parser.py                  # parse_tool_calls(), strip_thinking(), scalar coercion
├── web/
│   ├── __init__.py
│   ├── __main__.py                    # Web GUI entrypoint (`python -m StudentWallet.web`)
│   ├── app.py                         # Flask API + human-in-the-loop interrupt bridge
│   └── templates/
│       └── index.html                 # Browser chat, approval banner & live telemetry UI
└── tests/
    ├── __init__.py
    └── test_student_wallet.py         # Offline unit & integration test suite
```

---

## Setup & Installation

Run from the parent directory containing `StudentWallet/`:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r StudentWallet/requirements.txt
cp StudentWallet/.env.example .env
```

Optional PostgreSQL setup (when `DATABASE_URL` is omitted, StudentWallet falls back to
`InMemorySaver` and `InMemoryLongTermMemory`):

```bash
createdb student_wallet
```

When `DATABASE_URL` is configured, `create_agent(..., init_schema=True)` automatically:
1. Executes `StudentWallet/db/schema.sql` (`agent_sessions`, `agent_events`, `agent_facts`).
2. Calls `PostgresSaver.setup()` to create LangGraph's checkpoint tables.

---

## Configuration Reference (`.env`)

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `STUDENT_ID` | **Yes** (or demo UI) | — | Authenticated student scope for sessions, threads, facts, and tools. |
| `DATABASE_URL` | No | `None` | PostgreSQL connection URI (`postgresql://user:pass@localhost:5432/student_wallet`). |
| `MODEL_PATH` | Conditional | `None` | Path to local `.gguf` model file (optional in Flask web demo mode). |
| `ACCOUNT_ID` | No | `None` | Optional positive integer account ID injected via `runtime.context.account_id`. |
| `DEFAULT_CURRENCY` | No | `EUR` | 3-letter ISO 4217 currency code. |
| `TIMEZONE` | No | `UTC` | IANA timezone (e.g. `Europe/Berlin`) used for per-call date injection. |
| `CHAT_FORMAT` | No | `None` | Optional `llama.cpp` chat template override. |
| `N_CTX` | No | `4096` | Context window in tokens (`>= 256`). |
| `N_GPU_LAYERS` | No | `-1` | GPU layers (`-1` = all, `0` = CPU only). |
| `TEMPERATURE` | No | `0.1` | Sampling temperature (`>= 0.0`). |
| `MAX_NEW_TOKENS` | No | `512` | Max tokens generated per call (`>= 1`). |
| `TOOL_RESULT_MAX_CHARS` | No | `4000` | Truncation ceiling for tool outputs shown to the model (`>= 100`). |
| `TURN_BUDGET` | No | `30` | Max action credits per user turn. |
| `SESSION_BUDGET` | No | `300` | Max action credits per session. |
| `MAX_STEPS_PER_TURN` | No | `8` | Max LLM calls per user turn (loop guard). |
| `MAX_WRITES_PER_TURN` | No | `3` | Max `WRITE` tool executions per user turn. |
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
- **LangGraph Checkpointer (`PostgresSaver`)**: `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations` — stores `AgentState` (`messages` + `ledger`) keyed by `thread_id` (`student-<student_id>` when `resume=True`, or `session-<session_id>` when `resume=False`).
- **Agent Audit & Facts (`db/schema.sql`)**:
  - `agent_sessions(id, student_id, budget_policy, started_at, ended_at)`
  - `agent_events(id, session_id, turn_id, event_type, payload, cost, created_at)`
  - `agent_facts(id, student_id, fact, created_at)`

---

## Decorating & Registering Your Finance Tools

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
from StudentWallet.tools import agent_tool, register_tools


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


# Register globally for create_agent() / CLI / Flask GUI defaults:
register_tools(retrieve_todays_expenses, add_expense)
```

---

## Running the Agent (Web GUI, CLI & Python API)

Ensure the folder is named `StudentWallet` and run commands from its **parent** directory:

### 1. Local Flask Web GUI (Recommended for Testing)

```bash
python -m StudentWallet.web_app
# Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser
```

- If `MODEL_PATH` or `ALL_TOOLS` are not configured yet, the web app automatically activates a **rule-based demo model** and **demo wallet tools** (`tools/example_tools.py`) so you can immediately test tool calls, confirmation interrupts (`Approve` / `Decline`), budget telemetry, long-term student facts, and the audit event log.
- Pass `--strict` (`python -m StudentWallet.web --strict`) to require a real `MODEL_PATH` and registered tools, or `--resume` to continue a persistent student thread.

### 2. Interactive Terminal CLI

```bash
python -m StudentWallet
# Or resume persistent thread:
python -m StudentWallet --resume
```

Built-in CLI commands: `/facts`, `/remember <fact>`, `/quit` (or `/exit`).

### 3. Python API

```python
from StudentWallet import Settings, create_agent
from StudentWallet.cli import cli_confirm

settings = Settings.from_env()
with create_agent(settings, tools=my_tools, confirm=cli_confirm, resume=True) as agent:
    agent.remember("Monthly food budget is 250 EUR")
    reply = agent.ask("I spent 12.50 on lunch today")
    print(reply.text, reply.stop_reason, reply.budget, reply.tools_used)
```

> By default, `create_agent()` uses `confirm=deny_all`, which blocks any tool marked `confirm=True` until a real confirmation hook is provided.

---

## Running Tests

```bash
python -m unittest discover -s StudentWallet/tests -v
```