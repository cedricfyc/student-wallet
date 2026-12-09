# StudentWallet

LangGraph-based conversational finance-agent foundation. This version provides
agent orchestration, PostgreSQL-backed conversation persistence, student fact
memory, model-call/tool budgets, tool-call parsing, and optional human approval.

**Important scope boundary:** this project does not yet record income or expenses,
query balances, or maintain a financial ledger. Only `remember_fact` is currently
registered. Add validated finance tools and their database migrations before
using it as a source of financial truth.

## Project layout

```text
src/studentwallet/
  agent.py          Public create_agent() and ask() API; owns pool lifecycle
  graph.py          LangGraph nodes, routing, tool gate, model loop
  config.py         Environment configuration and immutable run context
  prompts.py        Assistant behavior and safety instructions
  budget.py         Pure action-budget and ledger calculations
  persistence.py    PostgresSaver + PostgresStore setup
  llm.py            Local GGUF model construction and token counting
  xml_parser.py     XML-like function-call parser for models without native tools
  tools/
    registry.py     Tool decorator and compact schema descriptions
    memory_tools.py Long-term student-fact memory tool
```

## 1. Start PostgreSQL

Docker example:

```bash
docker compose up -d
docker compose ps
```

This creates database `studentwallet` and role `studentwallet`. Change default
password before using outside local development.

Equivalent manual setup (run as PostgreSQL administrator):

```sql
CREATE ROLE studentwallet LOGIN PASSWORD 'replace-this-password';
CREATE DATABASE studentwallet OWNER studentwallet;
```

The role needs permission to create tables and indexes in the target schema.
The application connects to an existing database; it does not create the
PostgreSQL server, database, or login role.

## 2. Configure environment

```bash
cp .env.example .env
```

Set `STUDENT_ID`, `DATABASE_URL`, and `MODEL_PATH`. Keep `.env` out of version
control. Use an absolute path for the GGUF model.

## 3. Install

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\\Scripts\\activate
pip install -e .
```

`llama-cpp-python` may require platform-specific build instructions or a
prebuilt wheel matching your CPU/GPU/CUDA setup.

## 4. Run

```python
from studentwallet import create_agent
from studentwallet.config import Settings

settings = Settings.from_env()

with create_agent(settings) as agent:
    reply = agent.ask("Help me plan a monthly spending budget.")
    print(reply.text)
    print(reply.budget)
```

`create_agent(settings)` uses PostgreSQL by default. At startup it opens a
connection pool and calls `PostgresSaver.setup()` and `PostgresStore.setup()`.
These calls initialize LangGraph's persistence schema automatically. They do
not create the database itself or create finance-domain tables.

For tests or local experimentation without PostgreSQL:

```python
with create_agent(settings, use_database=False) as agent:
    print(agent.ask("Explain a simple zero-based budget.").text)
```

The in-memory saver/store lose state when process exits.

## 5. Persistence semantics

- **PostgresSaver / checkpointer:** graph state and conversation history for a
  `thread_id`. Reuse same thread ID to continue a conversation.
- **PostgresStore:** long-term records shared across threads. Current example
  stores short student facts under a student-specific namespace.
- **Budget ledger:** appended to graph state, so checkpointing persists it with
  the thread. Session totals are scoped to current `session_id`; resuming a
  thread in a new process starts a new session budget in this implementation.
- **Finance ledger:** not implemented. Do not infer actual account balances from
  messages or remembered facts.

Use `resume=True` to reuse `student-{STUDENT_ID}` thread. This is appropriate for
one active conversation per student. For multiple devices or concurrent sessions,
use explicit, independently managed thread IDs to avoid mixing conversations.

## 6. Adding future finance tools

Implement each tool in a dedicated module and register it in
`src/studentwallet/tools/__init__.py`. Use `@agent_tool(ToolKind.READ)` for
queries and `@agent_tool(ToolKind.WRITE, confirm=True)` for consequential
mutations. Tools should:

1. Validate inputs and currency/decimal precision.
2. Derive student/account identity from `ToolRuntime[Context]`, never trust
   model-supplied account IDs.
3. Use parameterized SQL and database transactions.
4. Enforce ownership in every query (`student_id` / account scope).
5. Return structured, concise results with explicit currency and timestamps.
6. Make writes idempotent where possible and support correction/audit history.

Create finance tables with versioned migrations (Alembic or equivalent). Do not
put finance schema creation into `PostgresSaver.setup()` or `PostgresStore.setup()`.

## 7. Operational notes

- The default confirmation callback denies writes requiring approval. Supply a
  real confirmation function in an interactive application.
- Close the agent with `with` or call `agent.close()` to close its pool.
- The parser expects `<function name="..."><param name="...">...</param></function>`.
  If model chat template supports native tool calls, replace XML parsing with
  native `bind_tools` integration and test tool-call behavior end-to-end.
- Run a security review before connecting real financial accounts or storing
  sensitive financial data. Add authentication, authorization, backups, TLS,
  migrations, audit logging, retention policy, and secret management.
