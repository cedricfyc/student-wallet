# StudentWallet

A command-line budget manager for students, driven by a small local LLM
(**MiniCPM5-1B**, GGUF) that calls tools using XML. Orchestration with
**LangGraph**, data in **PostgreSQL**.

The student types things like *"how much did I spend today?"* or *"add 12.50 for
lunch at the Mensa"*. The agent decides which tools to call, the tools read or
change the database, and the agent explains the result.

> **Status:** the agent framework, budget, memory, parser, schema, CLI and tests
> are complete. The **26 tool bodies are stubs** (`raise NotImplementedError`) for
> you to implement. Until then the agent runs but every tool answers "not implemented yet".

---

## 1. How it works

```
 you> how much did I spend today?
   |
   v
 [call_model] -- charges 1 credit --> MiniCPM5-1B --> "<tool_call>...</tool_call>"
   |                                                         |
   |  xml_parser.py turns the text into ToolCall objects  <--+
   v
 [run_tools]  for every call:  budget check -> (ask you to confirm?) -> charge
   |                           -> execute tool -> log -> result back into context
   v
 [call_model] -- sees <tool_response> --> "You spent 4.20 EUR today."
   |
   v
 [finalize] --> printed to the student
```

Everything that happens is appended to PostgreSQL (`agent_events`).

### Project layout

```
studentwallet/
├── db/schema.sql            bank tables + agent memory tables
├── db/seed.sql              optional demo data (student 1, account 1)
├── studentwallet/
│   ├── config.py            all settings (env vars)          <- start here
│   ├── budget.py            the agent's action budget        <- safety core
│   ├── graph.py             LangGraph loop + routing         <- control flow
│   ├── agent.py             wiring + StudentWalletAgent.ask()
│   ├── memory.py            short-term + long-term memory
│   ├── xml_parser.py        model text -> tool calls         <- adapt to your fine-tune
│   ├── prompts.py           system prompt                    <- adapt to your fine-tune
│   ├── llm.py               GGUF wrapper (+ fake model for tests)
│   ├── database.py          PostgreSQL helper (use it in tools)
│   ├── cli.py               command-line chat
│   └── tools/
│       ├── registry.py      @tool decorator, validation, prompt rendering
│       ├── common.py        build_money_result() and conventions
│       ├── read_tools.py    9 read tools      (1 credit each)
│       ├── planning_tools.py 8 planning tools (3 credits each)
│       └── write_tools.py   9 write tools     (5 credits each)
└── tests/                   31 tests, run offline
```

---

## 2. Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt            # llama-cpp-python compiles a native lib

cp .env.example .env                        # set MODEL_PATH and DATABASE_URL
createdb studentwallet
python -m studentwallet --init-db           # creates the tables
psql "$DATABASE_URL" -f db/seed.sql         # optional demo data

python -m studentwallet                     # chat (add --resume to recall old chats)
```

Smoke test with no model and no database (uses a scripted fake model):

```bash
python -m studentwallet --demo --no-db
```

Run the tests: `pytest`. They need neither the model, LangGraph nor PostgreSQL.

GPU: build llama-cpp-python with your backend (see its docs) and set `N_GPU_LAYERS=-1`.

---

## 3. The agent budget  (`budget.py`)

The agent must not be able to do "anything it wants". Every action costs credits,
and the limits are enforced **in Python before the action happens**; the model cannot
argue its way past them.

| Action | Cost |
|---|---|
| each model call | 1 (`LLM_CALL_COST`) |
| read tool | 1 |
| planning tool | 3 |
| write tool | 5 |

Four independent limits (all in `.env`):

| Limit | Default | Protects against |
|---|---|---|
| `TURN_BUDGET` | 30 credits per user query | expensive reasoning chains |
| `SESSION_BUDGET` | 300 credits per CLI session | slow overall runaway usage |
| `MAX_STEPS_PER_TURN` | 8 model calls | infinite tool-calling loops |
| `MAX_WRITES_PER_TURN` | 3 write calls | mass modification of data |

When a limit is hit the turn ends with a clear message (`stop_reason="budget"`).
Extra safeguards beyond the budget:

* **Confirmation:** tools with `requires_confirmation=True` (`modify_expense`,
  `remove_expense`, `remove_recurring_expense`, `set_budget`) pause and ask you
  `[y/N]` showing the exact call. A "no" costs no credits. If no confirmation hook
  is configured, risky tools are denied by default.
* **Validation:** unknown tools, unknown/missing arguments and wrong types are rejected
  before any tool code runs (the model gets the error and can retry).
* **Tool errors never crash the agent;** they are reported back to the model.

Every turn's final budget state is logged (`event_type = 'budget'`).
Change costs per tool with `@tool(kind=..., cost=N)`.

---

## 4. Memory  (`memory.py`)

* **Short-term:** the chat messages sent to the model. Limited to
  `N_CTX - MAX_NEW_TOKENS` tokens; when full, the *oldest whole turns* are dropped.
  The system prompt is always kept. Tool results are truncated to
  `TOOL_RESULT_MAX_CHARS`.
* **Long-term:** append-only log in `agent_events` of: `user_query`, `model_output`,
  `tool_call`, `tool_result`, `assistant_response`, `budget`. Query one conversation with:
  ```sql
  SELECT created_at, event_type, cost, payload FROM agent_events
  WHERE session_id = '...' ORDER BY id;
  ```
* `--resume` reloads the last 6 user/assistant messages from earlier sessions.
  (Budgets are per session and are **not** carried over.)

---

## 5. Implementing a tool

Open `tools/read_tools.py` (or the planning / write file), delete the
`raise NotImplementedError(...)` line and write the logic. Keep the signature,
type hints and docstring accurate; **the registry builds what the model sees from them.**

```python
@tool(kind=ToolKind.READ)
def retrieve_account_balance(account_id: int, as_of: Optional[str] = None) -> dict:
    """Get the current and available balance of an account.   # <- shown to the model

    Args:
        account_id: The account to look at.                      # <- parsed per argument
        as_of: ISO 8601 timestamp for a historical balance.
    """
    db = get_database()
    row = db.fetch_one("SELECT current_balance, currency, overdraft_limit "
                       "FROM account_balances WHERE account_id = %s", (account_id,))
    return build_money_result(
        {"current_balance": float(row["current_balance"]),
         "available_balance": float(row["current_balance"] + row["overdraft_limit"])},
        currency=row["currency"], period_start=as_of or now_iso(), period_end=as_of or now_iso(),
    )
```

Rules (also in `tools/common.py`):

* Return JSON-serialisable data (`Decimal`/`datetime` are converted with `str`, but prefer floats/ISO strings).
* Monetary results: currency + exact period + source timestamp via `build_money_result()`; ISO 8601 and explicit `Europe/Berlin`.
* Only the **first paragraph** of a docstring goes into the prompt; use later paragraphs for developer notes.
* Write tools: validate input, soft-delete only, add an `audit_log` row, run multi-statement changes inside `db.transaction()`.
* Raise `ValueError("clear message")` for bad input; the model sees it.
* If the account id or timezone is missing from a call, `graph.py` fills in the student's defaults.
* Keep calculations in code, never in the prompt: the LLM must not do arithmetic.

To add a **new tool**: write the decorated function in any tools module that `tools/__init__.py` imports. Nothing else to wire.

---

## 6. Adapting to your fine-tune  (**read this**)

I did not have access to the exact XML your MiniCPM5-1B was fine-tuned on, so:

* `xml_parser.py` accepts two layouts, JSON-in-tag
  (`<tool_call>{"name":..., "arguments":{...}}</tool_call>`) and pure XML
  (`<tool_call><name>..</name><arguments><k>v</k></arguments></tool_call>`).
  If your model uses another format, change **only** `xml_parser.py` (it must produce `ToolCall` objects).
* `prompts.py` holds the system prompt, the call-format example and the tool list
  rendering. Replace it with the exact prompt format used during fine-tuning if there is one.
* Tool results go back to the model as a `user` message wrapped in
  `<tool_response name="...">`, because many chat templates have no `tool` role. If your template has
  one, change `MemoryManager.record_tool_result` in `memory.py`.
* If the GGUF lacks a chat template, set `CHAT_FORMAT` (e.g. `chatml`).
* `<think>...</think>` blocks are stripped automatically.

Quick check of what the model really emits: run `python -m studentwallet`, ask something
that needs a tool, and read the `model_output` rows in `agent_events`.

---

## 7. Known limitations / ideas

* Only validated offline: parser, budget, registry, memory and the full agent loop (tests with a fake model).
  The LangGraph wiring (`build_graph`), `llama-cpp` loading and the PostgreSQL code were written but **not executed**
  in the environment this was generated in. Run `--demo --no-db` and `--init-db` first to confirm your install.
* Single student / account per process (`STUDENT_ID`, `ACCOUNT_ID`). Multi-user needs a login step.
* Token counting uses the model's tokenizer; the system prompt (about 1.5k tokens) is always in the window.
* Budget is not carried across sessions; add a table if you need daily or monthly agent quotas.
* Possible next steps: streaming output, a `/history` command, retry with a corrective prompt after tool errors,
  evaluation set of student questions with expected tool calls.
