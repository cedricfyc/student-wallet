# StudentWallet Agent Architecture

StudentWallet is a stateful, budget-enforced personal finance assistant built on **LangGraph**. It supports two interchangeable LLM execution paths—a **local GGUF model** (via `llama-cpp-python` using XML tool calls) and an **OpenAI API model** (via `langchain-openai` using native tool calling)—while sharing the same state schema, routing logic, budget guardrails, human-in-the-loop (HITL) confirmation flow, and PostgreSQL long-term memory.

---

## High-Level Workflow

```text
           ┌───────────────────────────────────────────────┐
           │                                               │
           ▼                                               │
START ──► call_model ──(tools)──► gate ──(approved fan-out)──► tools
           ▲   │                   │
           │   ├──(retry: XML)─────┘ (if no calls approved)
           │   │
           │   └──(answered / error / budget)──► END
           │
           └────(needs_revision / cancelled / validation_error)
```

---

## 1. Facade & Lifecycle (`agent.py`)

* **`create_agent()`** is the factory that wires together:
  * **`Settings`** & **`BudgetPolicy`** (loaded from environment/`.env`).
  * **`PostgresLongTermMemory`** (backed by `PostgresqlDatabase`) and `SimulatedBank` account initialization.
  * **Checkpointer**: Uses `InMemorySaver` (RAM-only short-term graph state; `PostgresSaver` is currently disabled).
  * **LLM & Graph**: Selects either `LlamaCppChatModel` + `build_graph` (`LLM_PROVIDER=local`) or `OpenAIChatModel` + `build_openai_graph` (`LLM_PROVIDER=openai`).
  * **Session & Thread IDs**: Starts a DB session (`agent_sessions`) and assigns `thread_id` (`student-<id>` if `resume=True`, else `session-<id>`).
* **`Agent.ask(text)`** executes one user turn:
  1. Generates a `turn_id`, builds an immutable `Context`, and logs `USER_QUERY`.
  2. Invokes the compiled LangGraph (`recursion_limit=100`).
  3. Loops while `__interrupt__` is present, calling the `confirm` callback (defaults to `deny_all` for safety) and resuming via `Command(resume=decision)`.
  4. Computes turn/session budget usage, logs `ASSISTANT_RESPONSE` and `BUDGET` events, and returns a `Reply(text, turn_id, stop_reason, budget, tools_used)`.
* **Memory helpers**: `remember(fact)`, `facts(limit)`, and `forget(fact)` manage persistent per-student facts; `close()` ends the DB session and closes the connection pool.

---

## 2. Configuration & Trusted Context (`config.py`)

* **`Settings`** (frozen dataclass): Validates environment variables (`STUDENT_ID`, `DATABASE_URL`, `LLM_PROVIDER`, `DEFAULT_CURRENCY`, `TIMEZONE`, context window sizes, and budget ceilings).
* **`Context`** (frozen dataclass): Injected into LangGraph nodes via `runtime.context`. Holds `settings`, `session_id`, and `policy` (exposing `student_id` and `account_id` safely so the model never supplies or spoofs identity arguments).

---

## 3. State, Graph & Routing (`state.py`, `graph.py`, `openai_graph.py`, `routing.py`)

* **`AgentState(MessagesState)`** persists per conversation thread:
  * `messages`: Conversation history.
  * `turn_id`: Current user query identifier.
  * `stop_reason`: Controls routing (`"tools"`, `"retry"`, `"answered"`, `"budget"`, `"error"`).
  * `approved`: Tool calls approved by `gate_node` for execution.
  * `ledger`: Append-only list (`Annotated[list[dict], operator.add]`) of `LedgerEntry` dicts tracking every charged LLM and tool action.
* **Routing**:
  * `route_after_model`: Routes `"tools"` → `gate`, `"retry"` → `call_model` (XML format self-correction), and anything else → `END`.
  * `route_after_gate`: Exits to `END` if `stop_reason != "tools"`; loops back to `call_model` if `approved` is empty (so the model sees rejection/validation feedback); otherwise fans out approved calls in parallel using LangGraph `Send("tools", ...)`.

---

## 4. Node Execution (`nodes.py`, `openai_nodes.py`)

Both execution paths use three nodes: `call_model`, `gate`, and `tools` (`ToolNode(tools, handle_tool_errors=True)`). `OpenAIAgentNodes` subclasses `AgentNodes` to reuse budget, logging, and fact-caching helpers.

### `call_model_node`
1. **Tool Error Inspection**: Checks trailing `ToolMessage`s for runtime errors. If found, triggers a replay-safe `interrupt({"type": "tool_error", ...})` before any side effects so the user can supply optional `feedback`.
2. **Audit Logging**: Logs trailing tool results to `agent_events`.
3. **Budget Check (Steps & Credits)**: Charges `llm_call_cost` (`ActionType.LLM`). If `BudgetExceeded` is raised, stops immediately with `stop_reason="budget"`.
4. **Prompt Assembly & Trimming**:
   * Injects base system prompt, `date_context` (current date and month boundaries), and per-turn cached `memory.facts()`.
   * Trims conversation history with `trim_messages(..., strategy="last", start_on="human")` to fit the available context window.
   * Passes messages through `_model_view()` to sanitize untrusted text and truncate tool outputs (`tool_result_max_chars`) without mutating full state.
5. **Token Check & Invocation**: Runs `check_tokens()` (prompt + max output tokens), invokes the model, records latency and actual token usage on the ledger entry, and logs `MODEL_OUTPUT`.

### `gate_node`
1. **Validation**: Verifies tool names exist and validates `category` arguments against `EXPENSE_CATEGORIES` for `add_expense` and `add_recurring_expense`.
2. **Pre-Interrupt Budget Check**: Atomically checks whether the valid batch fits the remaining budget before prompting the user.
3. **Human-in-the-Loop Confirmation**: For tools with `metadata["confirm"] == True`, triggers `interrupt({"type": "confirm_tool", "tool", "args", "kind", "cost"})`. Sorts outcomes into:
   * `approved`: Charged to the ledger, logged as `TOOL_CALL`, and sent to `tools`.
   * `revisions` (rejected with feedback): Returns a `ToolMessage` with `status: "needs_revision"` and `user_feedback`.
   * `declined` (plain rejection): Returns a `ToolMessage` with `status: "cancelled"` so the model does not retry.
   * `validation_failures`: Returns a `ToolMessage` with `status: "validation_error"`.

---

## 5. Local vs. OpenAI Execution Paths

| Aspect | Local Path (`llm.py`, `nodes.py`, `prompts.py`) | OpenAI Path (`openai_llm.py`, `openai_nodes.py`, `openai_prompts.py`) |
| :--- | :--- | :--- |
| **Model Backend** | `LlamaCppChatModel` (`llama_cpp.Llama` under a `threading.Lock`) | `OpenAIChatModel` (`langchain_openai.ChatOpenAI`) |
| **Tool Calling** | Custom XML `<function>` / `<param>` blocks parsed via `parse_tool_calls()`; malformed XML triggers `stop_reason="retry"` | Native `bind_tools()`; no XML retry loop |
| **Message View** | Converts `ToolMessage` to `<tool_response>` inside `HumanMessage`; merges consecutive user turns; strips `</think>` reasoning tags | Preserves native `AIMessage.tool_calls` and `ToolMessage.tool_call_id`; drops leading orphan `ToolMessage`s after trimming |
| **Token Counting** | Model's `tokenize()` method (fallback: `len / 4`) | `tiktoken` (`o200k_base` fallback) + precomputed `tool_schema_tokens` |

---

## 6. Action & Token Budget (`budget.py`)

Enforced in Python **before** any LLM or tool execution so the model cannot bypass limits:

* **Limits (`BudgetPolicy`)**: `turn_limit` (credits/turn), `session_limit` (credits/session), `max_steps_per_turn` (LLM calls/turn), `max_writes_per_turn` (write tools/turn), `max_tokens_per_turn`, and `max_tokens_per_session`.
* **Atomic Charging**: `charge()` validates an entire batch of actions all-or-nothing, raising `BudgetExceeded(scope, message)` if any ceiling would be breached.
* **Token Guard**: `check_tokens()` verifies `used_tokens + prompt_tokens + max_output_tokens <= limit` prior to every model call.

---

## 7. Long-Term Memory & Database (`memory.py`, `postgresql_database.py`, `schema.sql`)

* **`PostgresqlDatabase`**: Thin wrapper around `psycopg_pool.ConnectionPool` (cached per URL via `get_database()`), executing each query in a short transaction.
* **`PostgresLongTermMemory`** persists three tables defined in `schema.sql`:
  * `agent_sessions`: Session metadata, `budget_policy` (JSONB), `started_at`, `ended_at`.
  * `agent_events`: Full audit trail per `(session_id, turn_id)` with `event_type`, `payload` (JSONB), and `cost`.
  * `agent_facts`: Durable per-student facts injected into the system prompt on each turn.

---

## 8. Prompt-Injection Defense (`untrusted_text.py`)

* `hide_instructions()` inspects JSON tool outputs inside `_model_view()` before the model reads them.
* Specific text fields (`merchant`, `description`, `name`, `reason`, `void_reason`, `title`, `note`) are regex-matched against English and German prompt-injection patterns (e.g., rule overrides, role prefixes, tool-call syntax).
* Matches are replaced with `[hidden: this text looked like an instruction to the AI]` in the model's view only; the database and audit logs retain the original values. User confirmation in `gate_node` serves as the final defense for write actions.