"""Tool discovery.

Declare each tool in any module of this package with the decorator:

    from studentwallet.tools.registry import ToolKind, agent_tool

    @agent_tool(ToolKind.READ)
    def retrieve_todays_expenses(runtime: ToolRuntime[Context]) -> str: ...

    @agent_tool(ToolKind.WRITE, confirm=True)
    def add_expense(amount: float, description: str, runtime: ToolRuntime[Context]) -> str: ...

Every decorated tool found in the package ends up in ALL_TOOLS, which
create_agent() hands to the graph (ToolNode + prompt). No manual list to maintain.
"""
from __future__ import annotations

import importlib
import pkgutil

from langchain_core.tools import BaseTool

_SKIP = {"registry", "regex_expressions"}


def _discover() -> list[BaseTool]:
    found: dict[str, BaseTool] = {}
    for info in pkgutil.iter_modules(__path__):
        if info.name in _SKIP:
            continue
        module = importlib.import_module(f"{__name__}.{info.name}")
        for obj in vars(module).values():
            if isinstance(obj, BaseTool) and obj.metadata and "kind" in obj.metadata:
                found.setdefault(obj.name, obj)
    return sorted(found.values(), key=lambda t: t.name)


ALL_TOOLS: list[BaseTool] = _discover()
