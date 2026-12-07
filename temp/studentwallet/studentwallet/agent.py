"""Assembles the whole agent and exposes one simple method: `ask()`.

`create_agent()` is the single place where objects are created and connected
(dependency injection), so tests and the CLI can swap pieces:

    agent = create_agent(settings)                                # real model + PostgreSQL
    agent = create_agent(settings, use_database=False)            # in-memory log
    agent = create_agent(settings, model=ScriptedChatModel([...]))# fake model
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from studentwallet.budget import AgentBudget, BudgetPolicy
from studentwallet.config import Settings
from studentwallet.graph import AgentRuntime, AgentState, ConfirmFn, build_graph, deny_all
from studentwallet.llm import ChatModel
from studentwallet.memory import EventStore, InMemoryEventStore, MemoryManager, PostgresEventStore
from studentwallet.prompts import build_system_prompt
from studentwallet.tools import REGISTRY


@dataclass
class AgentReply:
    """What `ask()` returns."""

    text: str                                   # answer for the student
    stop_reason: str                            # "answered" | "budget" | "error"
    tools_used: list[str] = field(default_factory=list)
    budget: dict[str, Any] = field(default_factory=dict)


class StudentWalletAgent:
    def __init__(self, runtime: AgentRuntime, graph) -> None:
        self.runtime = runtime
        self._graph = graph

    def ask(self, user_text: str) -> AgentReply:
        """Handle one user query: run the graph and log everything."""
        rt = self.runtime
        rt.budget.start_turn()                       # fresh per-turn budget
        turn_id = rt.memory.new_turn_id()
        rt.memory.record_user_query(turn_id, user_text)

        initial: AgentState = {"turn_id": turn_id, "pending_calls": [],
                               "tools_used": [], "retry": False}
        final: AgentState = self._graph.invoke(initial)

        text = final.get("final_response", "")
        stop_reason = final.get("stop_reason", "error")
        # Answers written by the graph (budget/error notices) were already put
        # into the context by `finalize`, so they are only logged here.
        rt.memory.record_final_response(turn_id, text, in_context=False)
        rt.memory.record_budget(turn_id, rt.budget.summary())
        return AgentReply(text=text, stop_reason=stop_reason,
                          tools_used=final.get("tools_used", []),
                          budget=rt.budget.summary())


def create_agent(
    settings: Settings,
    *,
    use_database: bool = True,
    model: Optional[ChatModel] = None,
    confirm: ConfirmFn = deny_all,
    resume: bool = False,
    store: Optional[EventStore] = None,
) -> StudentWalletAgent:
    """Build a ready-to-use agent.

    Args:
        settings: configuration (Settings.from_env()).
        use_database: False -> keep the long-term log in memory (not persistent).
        model: custom ChatModel; default loads the GGUF at settings.model_path.
        confirm: callback that approves risky tool calls (default: deny all).
        resume: load the last few exchanges from long-term memory.
        store: custom EventStore (overrides use_database).
    """
    if model is None:
        from studentwallet.llm import LlamaCppChatModel
        model = LlamaCppChatModel(settings)

    if store is None:
        if use_database:
            from studentwallet.database import get_database
            store = PostgresEventStore(get_database(settings))
        else:
            store = InMemoryEventStore()

    policy = BudgetPolicy(
        turn_limit=settings.turn_budget,
        session_limit=settings.session_budget,
        max_steps_per_turn=settings.max_steps_per_turn,
        max_writes_per_turn=settings.max_writes_per_turn,
        llm_call_cost=settings.llm_call_cost,
    )
    session_id = store.start_session(settings.student_id, policy.__dict__)

    memory = MemoryManager(
        store=store,
        session_id=session_id,
        system_prompt=build_system_prompt(REGISTRY, settings),
        # Leave room in the window for the model's own answer.
        max_context_tokens=settings.n_ctx - settings.max_new_tokens,
        count_tokens=model.count_tokens,
    )
    if resume:
        memory.restore_from_long_term(settings.student_id)

    runtime = AgentRuntime(
        llm=model, memory=memory, budget=AgentBudget(policy),
        registry=REGISTRY, settings=settings, confirm=confirm,
    )
    return StudentWalletAgent(runtime, build_graph(runtime))
