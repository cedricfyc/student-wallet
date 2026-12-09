"""Agent facade: model + tools + checkpointer + long-term memory + budgeted graph.

    agent = create_agent(settings, confirm=cli_confirm, resume=True)
    reply = agent.ask("I spent 12.50 on lunch")
    print(reply.text, reply.budget)
    agent.close()
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from studentwallet.budget import BudgetPolicy, Usage, tools_used, usage
from studentwallet.config import Context, Settings
from studentwallet.graph import build_graph
from studentwallet.memory import (
    ASSISTANT_RESPONSE, BUDGET, ERROR, USER_QUERY,
    InMemoryLongTermMemory, LongTermMemory, PostgresLongTermMemory,
)

SCHEMA_PATH = Path(__file__).parent / "db" / "schema.sql"

# Receives {"tool", "args", "kind", "cost"}; returns True to allow the tool.
ConfirmFn = Callable[[dict], bool]


def deny_all(request: dict) -> bool:
    """Safe default: risky tools never run unless a real hook is given."""
    return False


@dataclass
class Reply:
    text: str
    turn_id: str
    stop_reason: str
    budget: Usage
    tools_used: list[str]


class Agent:
    def __init__(self, graph, memory: LongTermMemory, settings: Settings, policy: BudgetPolicy,
                 session_id: str, thread_id: str, confirm: ConfirmFn, cleanup: Callable[[], None]):
        self.graph, self.memory = graph, memory
        self.settings, self.policy = settings, policy
        self.session_id, self.thread_id = session_id, thread_id
        self.confirm, self._cleanup = confirm, cleanup

    def ask(self, text: str) -> Reply:
        turn_id = str(uuid.uuid4())
        config = {"configurable": {"thread_id": self.thread_id}, "recursion_limit": 100}
        context = Context(self.settings, self.session_id, self.policy)
        self.memory.log_event(self.session_id, turn_id, USER_QUERY, {"content": text})

        try:
            # The checkpointer already holds the earlier messages and ledger of this
            # thread; we only add the new user message.
            result = self.graph.invoke(
                {"messages": [HumanMessage(text)], "turn_id": turn_id,
                 "stop_reason": "", "approved": []},
                config, context=context,
            )
            # interrupt() ends the run early; ask the user, then resume until done.
            while result.get("__interrupt__"):
                allowed = self.confirm(result["__interrupt__"][0].value)
                result = self.graph.invoke(Command(resume=allowed), config, context=context)

            last = result["messages"][-1]
            final = last.content if isinstance(last, AIMessage) and not last.tool_calls else ""
            stop = result.get("stop_reason") or "answered"
            ledger = result.get("ledger", [])
            if not final:
                final, stop = "Sorry, I could not produce an answer.", "error"
        except Exception as exc:
            self.memory.log_event(self.session_id, turn_id, ERROR,
                                  {"type": type(exc).__name__, "message": str(exc)})
            final, stop, ledger = "Internal error while processing your request.", "error", []

        used = usage(ledger, turn_id, self.session_id)
        self.memory.log_event(self.session_id, turn_id, ASSISTANT_RESPONSE, {"content": final})
        self.memory.log_event(self.session_id, turn_id, BUDGET, dict(used))
        return Reply(str(final), turn_id, stop, used, tools_used(ledger, turn_id))

    def close(self) -> None:
        self.memory.end_session(self.session_id)
        self._cleanup()


def create_agent(
    settings: Optional[Settings] = None,
    *,
    model=None,
    tools: Optional[list] = None,
    memory: Optional[LongTermMemory] = None,
    checkpointer=None,
    confirm: ConfirmFn = deny_all,
    resume: bool = False,
    init_schema: bool = True,
) -> Agent:
    """resume=True: continue the student's one persistent conversation thread.
    resume=False: start a fresh thread for this CLI session."""
    settings = settings or Settings.from_env()
    policy = BudgetPolicy.from_settings(settings)
    cleanup = lambda: None

    # --- long-term memory (ours) and checkpointer (LangGraph's) -------------
    if settings.database_url:
        from studentwallet.database import get_database
        db = get_database(settings)
        if init_schema:
            db.init_schema(SCHEMA_PATH)
        memory = memory or PostgresLongTermMemory(db)
        cleanup = db.close

        if checkpointer is None:
            import psycopg
            from psycopg.rows import dict_row
            from langgraph.checkpoint.postgres import PostgresSaver

            conn = psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row)
            checkpointer = PostgresSaver(conn)
            checkpointer.setup()               # creates LangGraph's own tables
            def cleanup(conn=conn, db=db):
                conn.close()
                db.close()
    else:
        from langgraph.checkpoint.memory import InMemorySaver
        memory = memory or InMemoryLongTermMemory()
        checkpointer = checkpointer or InMemorySaver()

    if model is None:
        from studentwallet.llm import load_chat_model      # ASSUMED name: adapt to your llm.py
        model = load_chat_model(settings)
    if tools is None:
        from studentwallet.tools import ALL_TOOLS           # ASSUMED name: adapt to your tools package
        tools = ALL_TOOLS

    session_id = memory.start_session(settings.student_id, {
        "turn_limit": policy.turn_limit, "session_limit": policy.session_limit,
        "max_steps_per_turn": policy.max_steps_per_turn,
        "max_writes_per_turn": policy.max_writes_per_turn,
        "llm_call_cost": policy.llm_call_cost,
    })
    thread_id = f"student-{settings.student_id}" if resume else f"session-{session_id}"
    graph = build_graph(model, tools, settings, memory, checkpointer=checkpointer)
    return Agent(graph, memory, settings, policy, session_id, thread_id, confirm, cleanup)
