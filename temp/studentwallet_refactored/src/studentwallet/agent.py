"""Public agent API and resource ownership."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from studentwallet.budget import BudgetPolicy, tools_used, usage
from studentwallet.config import Context, Settings
from studentwallet.graph import build_graph
from studentwallet.tools import TOOLS

ConfirmFn = Callable[[dict], bool]


def deny_all(request: dict) -> bool:
    """Safe default: reject every tool requiring human confirmation."""
    return False


@dataclass
class AgentReply:
    """Stable result object returned by StudentWalletAgent.ask()."""

    text: str
    stop_reason: str
    tools_used: list[str] = field(default_factory=list)
    budget: dict[str, Any] = field(default_factory=dict)


class StudentWalletAgent:
    """A single agent instance with one thread and one usage session."""

    def __init__(
        self, graph, context: Context, thread_id: str,
        confirm: ConfirmFn, persistence=None,
    ) -> None:
        self.graph = graph
        self.context = context
        self.thread_id = thread_id
        self.confirm = confirm
        self.persistence = persistence
        self._closed = False

    def ask(self, user_text: str) -> AgentReply:
        """Run one user turn, resuming graph if approval interrupts execution."""
        if self._closed:
            raise RuntimeError("Agent is closed")
        if not user_text or not user_text.strip():
            raise ValueError("user_text must not be empty")

        config = {"configurable": {"thread_id": self.thread_id}}
        turn_id = str(uuid.uuid4())
        result = self.graph.invoke(
            {
                "messages": [HumanMessage(user_text.strip())],
                "turn_id": turn_id,
                "stop_reason": "",
                "approved": [],
            },
            config,
            context=self.context,
        )

        while result.get("__interrupt__"):
            request = result["__interrupt__"][0].value
            decision = bool(self.confirm(request))
            result = self.graph.invoke(
                Command(resume=decision), config, context=self.context
            )

        ledger = result.get("ledger", [])
        return AgentReply(
            text=str(result["messages"][-1].content),
            stop_reason=result.get("stop_reason") or "error",
            tools_used=tools_used(ledger, turn_id),
            budget=usage(ledger, turn_id, self.context.session_id),
        )

    def close(self) -> None:
        """Release owned database resources. Safe to call more than once."""
        if self._closed:
            return
        if self.persistence is not None:
            self.persistence.close()
        self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()


def create_agent(
    settings: Settings,
    *,
    use_database: bool = True,
    model=None,
    confirm: ConfirmFn = deny_all,
    resume: bool = False,
    checkpointer=None,
    store=None,
    tools=None,
) -> StudentWalletAgent:
    """Build agent. Inject model/checkpointer/store for tests.

    If use_database=True, PostgreSQL persistence is initialized automatically.
    The database itself must already exist and be reachable.
    """
    if model is None:
        if not settings.model_path:
            raise ValueError("MODEL_PATH is required when no model instance is injected")
        from studentwallet.llm import build_chat_model
        model = build_chat_model(settings)

    persistence = None
    if checkpointer is None and store is None:
        if use_database:
            if not settings.database_url:
                raise ValueError("DATABASE_URL is required when use_database=True")
            from studentwallet.persistence import postgres_persistence
            persistence = postgres_persistence(settings)
            checkpointer, store = persistence.checkpointer, persistence.store
        else:
            from langgraph.checkpoint.memory import InMemorySaver
            from langgraph.store.memory import InMemoryStore
            checkpointer, store = InMemorySaver(), InMemoryStore()
    elif checkpointer is None or store is None:
        raise ValueError("Inject both checkpointer and store, or neither")

    selected_tools = TOOLS if tools is None else tools
    try:
        graph = build_graph(
            model, selected_tools, settings,
            checkpointer=checkpointer, store=store,
        )
    except Exception:
        if persistence is not None:
            persistence.close()
        raise

    context = Context(
        settings=settings,
        session_id=str(uuid.uuid4()),
        policy=BudgetPolicy.from_settings(settings),
    )
    # resume=True reuses thread history. Session budget remains per process instance.
    thread_id = (
        f"student-{settings.student_id}"
        if resume else f"session-{context.session_id}"
    )
    return StudentWalletAgent(graph, context, thread_id, confirm, persistence)
