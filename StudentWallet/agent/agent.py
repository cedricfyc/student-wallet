"""Agent facade: model + tools + checkpointer + long-term memory + budgeted graph."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command
from langgraph.checkpoint.memory import InMemorySaver

from StudentWallet.agent.graph import build_graph
from StudentWallet.common.config import Context, Settings
from StudentWallet.common.enum import EventType
from StudentWallet.expansions.budget import BudgetPolicy, Usage, tools_used, usage
from StudentWallet.expansions.memory import PostgresLongTermMemory

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "schema.sql"

# Receives {"type", "tool", "args", "kind", "cost"}; returns bool or {"approved": bool, "feedback": str}.
ConfirmFn = Callable[[dict[str, Any]], bool | dict[str, Any]]


@dataclass
class Reply:
    text: str
    turn_id: str
    stop_reason: str
    budget: Usage
    tools_used: list[str]


class Agent:
    def __init__(
        self,
        graph,
        memory: PostgresLongTermMemory,
        settings: Settings,
        policy: BudgetPolicy,
        session_id: str,
        thread_id: str,
        confirm: ConfirmFn,
        cleanup: Callable[[], None],
    ) -> None:
        self.graph = graph
        self.memory = memory
        self.settings = settings
        self.policy = policy
        self.session_id = session_id
        self.thread_id = thread_id
        self.confirm = confirm
        self._cleanup = cleanup
        self._closed = False

    def __enter__(self) -> "Agent":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def ask(self, text: str) -> Reply:
        turn_id = str(uuid.uuid4())
        config = {"configurable": {"thread_id": self.thread_id}, "recursion_limit": 100}
        context = Context(self.settings, self.session_id, self.policy)
        self.memory.log_event(
            self.session_id, turn_id, EventType.USER_QUERY, {"content": text}
        )

        try:
            result = self.graph.invoke(
                {
                    "messages": [HumanMessage(text)],
                    "turn_id": turn_id,
                    "stop_reason": "",
                    "approved": [],
                },
                config=config,
                context=context,
            )

            while result.get("__interrupt__"):
                decision = self.confirm(result["__interrupt__"][0].value)
                result = self.graph.invoke(
                    Command(resume=decision), config=config, context=context
                )

            last = result["messages"][-1]
            final = (
                last.content
                if isinstance(last, AIMessage) and not last.tool_calls
                else ""
            )
            stop = result.get("stop_reason") or "answered"
            ledger = result.get("ledger", [])

            if not final:
                final, stop = "Sorry, I could not produce an answer.", "error"
        except Exception as exc:
            self.memory.log_event(
                self.session_id,
                turn_id,
                EventType.ERROR,
                {"type": type(exc).__name__, "message": str(exc)},
            )
            final, stop, ledger = (
                "Internal error while processing your request.",
                "error",
                [],
            )

        used = usage(ledger, turn_id, self.session_id)
        self.memory.log_event(
            self.session_id,
            turn_id,
            EventType.ASSISTANT_RESPONSE,
            {"content": str(final)},
        )
        self.memory.log_event(
            self.session_id, turn_id, EventType.BUDGET, {**used, "stop_reason": stop}
        )
        return Reply(str(final), turn_id, stop, used, tools_used(ledger, turn_id))

    def remember(self, fact: str) -> None:
        """Persist a durable fact about the current student."""
        self.memory.remember(self.settings.student_id, fact)

    def facts(self, limit: int = 10) -> list[str]:
        """Return recently stored long-term facts for the current student."""
        return self.memory.facts(self.settings.student_id, limit=limit)

    def forget(self, fact: str) -> None:
        """Delete a fact of the current student."""
        self.memory.forget(self.settings.student_id, fact)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self.memory.end_session(self.session_id)
            finally:
                self._cleanup()


def deny_all(request: dict) -> bool:
    """Safe default: risky tools never run unless a real confirmation hook is given."""
    return False


def create_agent(
    settings: Optional[Settings] = None,
    *,
    model=None,
    tools: Optional[list] = None,
    memory: Optional[PostgresLongTermMemory] = None,
    checkpointer=None,
    confirm: ConfirmFn = deny_all,
    resume: bool = False,
    init_schema: bool = True,
) -> Agent:
    """Create a configured ``Agent``.

    resume=True continues the student's persistent thread; resume=False starts fresh.
    """
    settings = settings or Settings.from_env()
    policy = BudgetPolicy.from_settings(settings)
    cleanup: Callable[[], None] = lambda: None

    # Long-term graph state, saving checkpoint to Postgres database
    """
    if settings.database_url:
        from StudentWallet.expansions.bank_simulation import SimulatedBank
        from StudentWallet.expansions.postgresql_database import get_database

        db = get_database(settings)
        if init_schema:
            db.init_schema(SCHEMA_PATH)
            bank = SimulatedBank(db)
            bank.init_schema()
            bank.seed_demo_data(settings.student_id, settings.default_currency)
        memory = memory or PostgresLongTermMemory(db)
        cleanup = db.close

        if checkpointer is None:
            import psycopg
            from langgraph.checkpoint.postgres import PostgresSaver
            from psycopg.rows import dict_row

            conn = psycopg.connect(
                settings.database_url, autocommit=True, row_factory=dict_row
            )
            checkpointer = PostgresSaver(conn)
            checkpointer.setup()

            def cleanup(conn=conn, db=db):
                try:
                    conn.close()
                finally:
                    db.close()
    else:
        from langgraph.checkpoint.memory import InMemorySaver
        if memory is None:
            raise ValueError("DATABASE_URL is required when no memory backend is provided")
        checkpointer = checkpointer or InMemorySaver()
    """

    # Short-term graph state, no saving checkpoint to Postgres database
    if settings.database_url:
        from StudentWallet.expansions.bank_simulation import SimulatedBank
        from StudentWallet.expansions.postgresql_database import get_database

        db = get_database(settings)
        bank = SimulatedBank(db)
        if init_schema:
            db.init_schema(SCHEMA_PATH)
            bank.init_schema()

        bank.init_account(
            settings.student_id,
            currency=settings.default_currency,
        )
        memory = memory or PostgresLongTermMemory(db)
        cleanup = db.close
    else:
        if memory is None:
            raise ValueError("DATABASE_URL is required when no memory backend is provided")

        # Short-term graph state stays in RAM; never checkpoint to Postgres.
    checkpointer = checkpointer or InMemorySaver()

    use_openai = settings.llm_provider == "openai"
    if model is None:
        if use_openai:
            from StudentWallet.agent.openai_agent.openai_llm import load_openai_chat_model

            model = load_openai_chat_model(settings)
        else:
            from StudentWallet.agent.llm import load_chat_model

            model = load_chat_model(settings)
    if tools is None:
        from StudentWallet.tools.tool_collection import ALL_TOOLS

        tools = ALL_TOOLS

    session_id = memory.start_session(
        settings.student_id,
        {
            "turn_limit": policy.turn_limit,
            "session_limit": policy.session_limit,
            "max_steps_per_turn": policy.max_steps_per_turn,
            "max_writes_per_turn": policy.max_writes_per_turn,
            "llm_call_cost": policy.llm_call_cost,
            "max_tokens_per_turn": policy.max_tokens_per_turn,
            "max_tokens_per_session": policy.max_tokens_per_session,
        },
    )
    thread_id = f"student-{settings.student_id}" if resume else f"session-{session_id}"

    # Use OpenAI API if set
    if use_openai:
        from StudentWallet.agent.openai_agent.openai_graph import build_openai_graph

        graph = build_openai_graph(model, tools, settings, memory, checkpointer=checkpointer)
    else:
        graph = build_graph(model, tools, settings, memory, checkpointer=checkpointer)

    return Agent(graph, memory, settings, policy, session_id, thread_id, confirm, cleanup)