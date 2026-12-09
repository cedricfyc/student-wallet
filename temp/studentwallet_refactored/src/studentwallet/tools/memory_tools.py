"""Long-term memory tool: facts about the student are saved in the PostgresStore."""

from __future__ import annotations

import uuid

from langchain.tools import ToolRuntime

from studentwallet.config import Context
from studentwallet.tools.registry import ToolKind, agent_tool


@agent_tool(ToolKind.WRITE, cost=1)
def remember_fact(fact: str, runtime: ToolRuntime[Context]) -> str:
    """Save a lasting fact or preference about the student (e.g. savings goal, rent day).

    Args:
        fact: One short sentence to remember for future conversations.
    """
    ns = ("student", str(runtime.context.settings.student_id), "facts")
    runtime.store.put(ns, uuid.uuid4().hex, {"fact": fact})
    return "saved"
