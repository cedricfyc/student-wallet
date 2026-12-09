"""Tool registry: how Python functions become tools the model can call.

You write a normal Python function, decorate it with `@tool(...)`, and the
registry takes care of the rest:

    @tool(kind=ToolKind.READ)
    def retrieve_account_balance(account_id: int, as_of: Optional[str] = None) -> dict:
        '''Current and available balance of an account.

        Args:
            account_id: Which account.
            as_of: ISO 8601 timestamp; defaults to now.
        '''
        ...

What the registry derives automatically
    * the tool description    <- the first paragraph of the docstring
    * parameter names/types   <- the function signature and type hints
    * parameter descriptions  <- the "Args:" section of the docstring
    * the compact tool list shown to the model (`render_compact`)
    * argument validation and type coercion (`execute`)

So: keep type hints and docstrings accurate - the 1B model only knows what the
registry renders from them.

Tool kinds and their default budget cost (see budget_obsolete.py):
    READ  = 1 credit   (look something up)
    PLAN  = 3 credits  (calculate / forecast / simulate)
    WRITE = 5 credits  (changes the database; also capped per turn)
"""

from __future__ import annotations

import inspect
import json
import re
import types
import typing
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Optional, get_args, get_origin, get_type_hints


class ToolKind(str, Enum):
    READ = "read"
    PLAN = "plan"
    WRITE = "write"


DEFAULT_COST = {ToolKind.READ: 1, ToolKind.PLAN: 3, ToolKind.WRITE: 5}


class ToolError(Exception):
    """The model called a tool wrongly (unknown tool, bad or missing argument).

    The message is sent back to the model so it can correct itself.
    """


@dataclass(frozen=True)
class ParamSpec:
    name: str
    type_name: str      # human-readable, e.g. "int", "str?" (the ? means optional)
    required: bool
    default: Any
    description: str


@dataclass(frozen=True)
class ToolSpec:
    """Everything the agent needs to know about one tool."""

    name: str
    func: Callable[..., Any]
    kind: ToolKind
    cost: int
    requires_confirmation: bool   # the human must approve before it runs
    description: str
    params: tuple[ParamSpec, ...]
    param_types: dict             # name -> real type hint (used for coercion)

    @property
    def is_write(self) -> bool:
        return self.kind is ToolKind.WRITE

    def compact_line(self) -> str:
        """One-line description for the system prompt (token-efficient)."""
        params = ", ".join(f"{p.name}:{p.type_name}" for p in self.params)
        confirm = ", needs user OK" if self.requires_confirmation else ""
        return (
            f"- {self.name}({params}) "
            f"[{self.kind.value}, cost {self.cost}{confirm}]: {self.description}"
        )


class ToolRegistry:
    """A name -> ToolSpec lookup with argument validation."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    # ---------------------------------------------------------------- lookup
    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"tool '{spec.name}' is registered twice")
        self._tools[spec.name] = spec

    def get(self, name: str) -> Optional[ToolSpec]:
        return self._tools.get(name)

    def all(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def names(self) -> list[str]:
        return list(self._tools)

    def render_compact(self) -> str:
        """The tool list inserted into the system prompt."""
        return "\n".join(spec.compact_line() for spec in self._tools.values())

    # -------------------------------------------------------------- execution
    def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        defaults: Optional[dict[str, Any]] = None,
    ) -> Any:
        """Validate `arguments`, coerce their types and run the tool.

        Args:
            name: tool name as emitted by the model.
            arguments: raw arguments parsed from the model's XML.
            defaults: values filled in when the model omitted them (e.g. the
                student's account_id and timezone). Small models often forget
                these, so we supply them rather than failing.

        Raises:
            ToolError: unknown tool / unexpected, missing or ill-typed argument.
            NotImplementedError: the tool body is still a stub.
            Exception: anything the tool itself raises.
        """
        spec = self.get(name)
        if spec is None:
            raise ToolError(
                f"unknown tool '{name}'. Available tools: {', '.join(self.names())}"
            )

        args = dict(arguments or {})
        known = {p.name for p in spec.params}

        unexpected = sorted(set(args) - known)
        if unexpected:
            raise ToolError(
                f"'{name}' has no argument(s) {unexpected}. "
                f"Valid arguments: {sorted(known)}"
            )

        for key, value in (defaults or {}).items():
            if key in known and args.get(key) is None:
                args[key] = value

        missing = [p.name for p in spec.params if p.required and args.get(p.name) is None]
        if missing:
            raise ToolError(f"'{name}' is missing required argument(s): {missing}")

        coerced = {
            key: _coerce(value, spec.param_types[key], key)
            for key, value in args.items()
            if value is not None
        }
        return spec.func(**coerced)


# The global registry that the `@tool` decorator fills by default.
REGISTRY = ToolRegistry()


def tool(
    kind: ToolKind,
    *,
    cost: Optional[int] = None,
    requires_confirmation: bool = False,
    registry: Optional[ToolRegistry] = None,
):
    """Decorator that registers a function as an agent tool.

    Args:
        kind: READ, PLAN or WRITE (decides the default cost and write limits).
        cost: override the default credit cost for this tool.
        requires_confirmation: if True, the CLI asks the human to approve the
            exact call before it runs (use it for anything destructive).
        registry: register somewhere other than the global REGISTRY (tests).
    """

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        description, arg_docs = _parse_docstring(func.__doc__)
        hints = get_type_hints(func)
        params = []
        for pname, p in inspect.signature(func).parameters.items():
            required = p.default is inspect.Parameter.empty
            hint = hints.get(pname, Any)
            type_name = _type_name(hint)
            if not required and not type_name.endswith("?"):
                type_name += "?"
            params.append(
                ParamSpec(
                    name=pname,
                    type_name=type_name,
                    required=required,
                    default=None if required else p.default,
                    description=arg_docs.get(pname, ""),
                )
            )
        spec = ToolSpec(
            name=func.__name__,
            func=func,
            kind=kind,
            cost=DEFAULT_COST[kind] if cost is None else cost,
            requires_confirmation=requires_confirmation,
            description=description,
            params=tuple(params),
            param_types={k: v for k, v in hints.items() if k != "return"},
        )
        (registry or REGISTRY).register(spec)
        return func

    return decorator


# --------------------------------------------------------------------- helpers
def _parse_docstring(doc: Optional[str]) -> tuple[str, dict[str, str]]:
    """Split a Google-style docstring into (description, {arg: text})."""
    doc = inspect.cleandoc(doc or "")
    head, _, rest = doc.partition("Args:")
    # Only the FIRST paragraph goes to the model. Later paragraphs ("Owner:",
    # "Safety:" notes) are for human developers and would waste prompt tokens.
    description = " ".join(head.strip().split("\n\n")[0].split())

    arg_docs: dict[str, str] = {}
    base_indent: Optional[int] = None
    current: Optional[str] = None
    for line in rest.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^(Returns?|Raises?|Notes?|Examples?):", stripped):
            break
        indent = len(line) - len(line.lstrip())
        if base_indent is None:
            base_indent = indent
        match = re.match(r"^(\w+)\s*(?:\(.*?\))?:\s*(.*)$", stripped)
        if indent <= base_indent and match:
            current = match.group(1)
            arg_docs[current] = match.group(2)
        elif current:  # continuation line of the previous argument
            arg_docs[current] += " " + stripped
    return description, arg_docs


def _unwrap_optional(hint: Any) -> Any:
    """Optional[X] / X | None  ->  X ; anything else is returned unchanged."""
    if get_origin(hint) in (typing.Union, types.UnionType):
        non_none = [a for a in get_args(hint) if a is not type(None)]
        if len(non_none) == 1:
            return non_none[0]
    return hint


def _type_name(hint: Any) -> str:
    inner = _unwrap_optional(hint)
    name = getattr(inner, "__name__", None) if get_origin(inner) is None else None
    name = name or str(inner).replace("typing.", "")
    return name + "?" if inner is not hint else name


def _coerce(value: Any, hint: Any, pname: str) -> Any:
    """Convert `value` to the declared type, or raise ToolError."""
    hint = _unwrap_optional(hint)
    try:
        if hint is bool:
            if isinstance(value, str):
                if value.strip().lower() in ("true", "1", "yes"):
                    return True
                if value.strip().lower() in ("false", "0", "no"):
                    return False
                raise ValueError
            return bool(value)
        if hint is int:
            if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
                raise ValueError
            return int(value)
        if hint is float:
            return float(value)
        if hint is str:
            if isinstance(value, str):
                return value
            return json.dumps(value) if isinstance(value, (dict, list)) else str(value)
        if hint is dict or get_origin(hint) is dict:
            if isinstance(value, str):
                value = json.loads(value)
            if not isinstance(value, dict):
                raise ValueError
            return value
    except (ValueError, TypeError) as exc:
        raise ToolError(
            f"argument '{pname}' must be of type {_type_name(hint)}, got {value!r}"
        ) from exc
    return value
