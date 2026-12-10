"""Tool decorator: LangChain's ``@tool`` + StudentWallet budget/confirmation metadata."""

from typing import Any, Callable, Optional

from langchain_core.tools import tool

from StudentWallet.common.enum import ToolKind, default_cost


def agent_tool(
    tool_kind: ToolKind | str,
    *,
    cost: Optional[int] = None,
    confirm: bool = False,
):
    """Wrap a Python function with ``@tool(parse_docstring=True)`` and budget metadata.

    Stored in ``tool.metadata`` as ``{"kind", "cost", "confirm"}``.
    """
    kind = tool_kind if isinstance(tool_kind, ToolKind) else ToolKind(tool_kind)

    def decorator(func: Callable[..., Any]):
        t = tool(parse_docstring=True)(func)
        # Keep only the first docstring paragraph for compact prompts on small models.
        t.description = (t.description or "").split("\n\n")[0].strip()
        t.metadata = {
            "kind": kind.value,
            "cost": default_cost[kind] if cost is None else cost,
            "confirm": confirm,
        }
        return t

    return decorator


def render_compact(tools: list) -> str:
    """Render a token-efficient tool list for the system prompt."""
    if not tools:
        return "(no tools registered)"

    lines: list[str] = []
    for t in tools:
        raw_schema = getattr(t, "tool_call_schema", None)
        if raw_schema is None:
            schema: dict[str, Any] = {}
        elif isinstance(raw_schema, dict):
            schema = raw_schema
        else:
            schema = raw_schema.model_json_schema()  # injected ToolRuntime args excluded

        required = set(schema.get("required", []))
        params = ", ".join(
            f"{name}:{_type(prop)}{'' if name in required else '?'}"
            for name, prop in schema.get("properties", {}).items()
        )
        meta = t.metadata or {}
        kind = meta.get("kind", ToolKind.READ.value)
        cost = meta.get("cost", 0)
        confirm = ", needs user OK" if meta.get("confirm", False) else ""
        lines.append(
            f"- {t.name}({params}) [{kind}, cost {cost}{confirm}]: {t.description}"
        )
    return "\n".join(lines)


def _type(prop: dict[str, Any]) -> str:
    if "type" in prop:
        return prop["type"]
    types = [
        a["type"]
        for a in prop.get("anyOf", [])
        if a.get("type") not in (None, "null")
    ]
    return "/".join(types) or "any"