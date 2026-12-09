"""Parse model output into LangChain-style tool calls.

Expected format:

    <function name="add_expense">
        <param name="amount">12.50</param>
        <param name="description">lunch</param>
    </function>

Supports multiple calls, a missing closing </function>, <think> removal,
scalar conversion (int, float, bool, null, JSON) and XML entity decoding.

Calls are returned as dicts {"name", "args", "id", "type"} because that is what
AIMessage.tool_calls, ToolNode and graph.py expect.
"""
from __future__ import annotations

import html
import json
import uuid
from dataclasses import dataclass
from typing import Any

from studentwallet.tools.regex_expressions import RegexExpressions


@dataclass
class ParseResult:
    calls: list[dict]    # LangChain tool calls
    text: str            # response with function blocks removed (user-visible)
    errors: list[str]
    raw: str             # response after <think> removal, function blocks kept


def strip_thinking(text: str) -> str:
    """Remove model reasoning before parsing or displaying output."""
    if "</think>" in text:               # templates that pre-fill <think>
        text = text.rsplit("</think>", 1)[1]
    return RegexExpressions._THINK_RE.sub("", text).strip()


def parse_tool_calls(text: str) -> ParseResult:
    text = strip_thinking(text)
    calls: list[dict] = []
    errors: list[str] = []

    for match in RegexExpressions._FUNCTION_RE.finditer(text):   # positional: arg is `string`
        body = (match.group(2) or "").strip()
        try:
            name, args = _parse_function(match.group(1), body)
            calls.append({"name": name, "args": args,
                          "id": f"call_{uuid.uuid4().hex[:12]}", "type": "tool_call"})
        except ValueError as exc:
            errors.append(f"{exc}: {body[:120]!r}")

    remaining = RegexExpressions._FUNCTION_RE.sub("", text).strip()
    return ParseResult(calls=calls, text=remaining, errors=errors, raw=text)


def _parse_function(attributes: str, body: str) -> tuple[str, dict[str, Any]]:
    name_match = RegexExpressions._NAME_RE.search(attributes)
    if not name_match or not name_match.group(1).strip():
        raise ValueError("Function is missing its name attribute")
    name = name_match.group(1).strip()

    args: dict[str, Any] = {}
    for match in RegexExpressions._PARAM_RE.finditer(body):
        param_match = RegexExpressions._PARAM_NAME_RE.search(match.group(1))
        if not param_match or not param_match.group(1).strip():
            raise ValueError("Parameter is missing its name attribute")
        args[param_match.group(1).strip()] = _coerce_scalar(match.group(2))
    return name, args


def _coerce_scalar(value: str) -> Any:
    """'12.50' -> 12.5, 'true' -> True, 'null' -> None, '[1,2]' -> list, else str."""
    value = html.unescape(value.strip())
    if value in ("true", "false", "null") or (value and value[0] in '[{-0123456789'):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            pass
    return value
