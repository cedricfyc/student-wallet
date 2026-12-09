"""Tool decorator: LangChain's `@tool` + budget metadata, and the prompt renderer.

LangChain already derives description, parameter schema and validation from the
function. Hidden arguments (account_id, timezone, ...) come from
`runtime: ToolRuntime[Context]`, which is never shown to the model.

The only thing added here is metadata: {kind, cost, confirm}.

    @agent_tool(ToolKind.WRITE, confirm=True)
    def add_expense(amount: float, description: str, runtime: ToolRuntime[Context]) -> str:
        '''Record an expense.

        Args:
            amount: Amount in the default currency.
            description: What it was spent on.
        '''
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Callable, Optional

from langchain_core.tools import tool


class ToolKind(str, Enum):
    READ = "read"
    PLAN = "plan"
    WRITE = "write"


default_cost = {ToolKind.READ: 1, ToolKind.PLAN: 3, ToolKind.WRITE: 5}


def agent_tool(tool_kind: ToolKind, *, cost: Optional[int] = None, confirm: bool = False):
    """`@tool(parse_docstring=True)` + {kind, cost, confirm} stored in `tool.metadata`."""

    def decorator(func: Callable[..., Any]):
        t = tool(parse_docstring=True)(func)
        t.description = t.description.split("\n\n")[0].strip()
        t.metadata = {
            "kind": tool_kind.value,          # graph.py / budget.py read "kind"
            "cost": default_cost[tool_kind] if cost is None else cost,
            "confirm": confirm,
        }
        return t

    return decorator


def render_compact(tools: list) -> str:
    """Token-efficient tool list for the system prompt."""
    lines = []
    for t in tools:
        s = t.tool_call_schema
        schema = s.model_json_schema() if hasattr(s, "model_json_schema") else s
        required = set(schema.get("required", []))
        params = ", ".join(
            f"{n}:{_type(p)}{'' if n in required else '?'}"
            for n, p in schema.get("properties", {}).items()
        )
        m = t.metadata
        confirm = ", needs user OK" if m["confirm"] else ""
        desc = " ".join(t.description.split())
        lines.append(f"- {t.name}({params}) [{m['kind']}, cost {m['cost']}{confirm}]: {desc}")
    return "\n".join(lines)


def _type(prop: dict) -> str:
    if "type" in prop:
        return prop["type"]
    return "/".join(a["type"] for a in prop.get("anyOf", [])
                    if a.get("type") not in (None, "null")) or "any"
