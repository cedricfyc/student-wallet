"""Tool decorator: LangChain's `@tool` + budget metadata.

LangGraph/LangChain already derive everything the old registry did:
    * description        <- docstring summary
    * parameter schema   <- signature + type hints (pydantic)
    * "Args:" texts      <- parse_docstring=True
    * validation/coercion<- pydantic, done by ToolNode
    * unknown tool / bad args -> error ToolMessage, done by ToolNode(handle_tool_errors=True)
    * hidden arguments   <- `runtime: ToolRuntime[Context]` (never shown to the model;
                            replaces the old `defaults` injection of account_id/timezone)

The only thing added here is the budget metadata (kind, cost, confirmation).
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Callable, Optional

from langchain.tools import tool


class ToolKind(str, Enum):
    READ = "read"     # 1 credit
    PLAN = "plan"     # 3 credits
    WRITE = "write"   # 5 credits, also capped per turn


DEFAULT_COST = {ToolKind.READ: 1, ToolKind.PLAN: 3, ToolKind.WRITE: 5}


def agent_tool(kind: ToolKind, *, cost: Optional[int] = None, confirm: bool = False):
    """`@tool(parse_docstring=True)` + {kind, cost, confirm} stored in `tool.metadata`."""

    def decorator(func: Callable[..., Any]):
        t = tool(parse_docstring=True)(func)
        t.description = t.description.split("\n\n")[0].strip()   # first paragraph only
        t.metadata = {
            "kind": kind.value,
            "cost": DEFAULT_COST[kind] if cost is None else cost,
            "confirm": confirm,
        }
        return t

    return decorator


def render_compact(tools: list) -> str:
    """Token-efficient tool list for the system prompt (the 1B model needs it)."""
    lines = []
    for t in tools:
        schema = t.tool_call_schema.model_json_schema()      # injected args excluded
        required = set(schema.get("required", []))
        params = ", ".join(
            f"{n}:{_type(p)}{'' if n in required else '?'}"
            for n, p in schema.get("properties", {}).items()
        )
        m = t.metadata
        confirm = ", needs user OK" if m["confirm"] else ""
        lines.append(f"- {t.name}({params}) [{m['kind']}, cost {m['cost']}{confirm}]: {t.description}")
    return "\n".join(lines)


def _type(prop: dict) -> str:
    if "type" in prop:
        return prop["type"]
    return "/".join(a["type"] for a in prop.get("anyOf", []) if a.get("type") not in (None, "null")) or "any"
