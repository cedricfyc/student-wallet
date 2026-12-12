"""Parse raw LLM text into LangChain-compatible XML function calls.

Expected XML format::

    <function name="retrieve_todays_expenses">
        <param name="category">food</param>
    </function>
"""

import html
import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from StudentWallet.tools.regex_expressions import RegexExpressions
from StudentWallet.common.enum import ToolCall


@dataclass
class ParseResult:
    """Result of parsing one model response."""

    calls: list[ToolCall] = field(default_factory=list)
    text: str = ""
    errors: list[str] = field(default_factory=list)
    raw: str = ""


def strip_thinking(text: str) -> str:
    """Remove model ``<think>...</think>`` reasoning traces before parsing or display."""
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]
    return RegexExpressions._THINK_RE.sub("", text).strip()


def parse_tool_calls(text: str) -> ParseResult:
    """Extract all XML ``<function>`` calls from a model reply."""
    cleaned = strip_thinking(text)
    calls: list[ToolCall] = []
    errors: list[str] = []

    normalized = RegexExpressions._SELF_CLOSING_FUNCTION_RE.sub(
        r"<function\1></function>", cleaned
    )

    for match in RegexExpressions._FUNCTION_RE.finditer(normalized):
        attributes = match.group(1)
        body = match.group(2).strip()
        try:
            calls.append(_parse_function(attributes, body))
        except ValueError as exc:
            errors.append(f"{exc}: {match.group(0)[:120]!r}")

    remaining = RegexExpressions._FUNCTION_RE.sub("", normalized).strip()

    if "<function" in remaining and not calls and not errors:
        errors.append("Malformed <function> tag (missing closing '>' or invalid syntax)")

    return ParseResult(
        calls=calls,
        text=remaining,
        errors=errors,
        raw=cleaned,
    )


def _parse_function(attributes: str, body: str) -> ToolCall:
    """Parse one ``<function>`` block into a LangChain ``ToolCall`` dict."""
    name_match = RegexExpressions._NAME_RE.search(attributes)
    if not name_match:
        raise ValueError("Function is missing its name attribute")

    name = name_match.group(1).strip()
    if not name:
        raise ValueError("Function name is empty")

    arguments: dict[str, Any] = {}
    for match in RegexExpressions._PARAM_RE.finditer(body):
        param_attrs = match.group(1)
        value = match.group(2)

        param_match = RegexExpressions._PARAM_NAME_RE.search(param_attrs)
        if not param_match:
            raise ValueError("Parameter is missing its name attribute")

        param_name = param_match.group(1).strip()
        if not param_name:
            raise ValueError("Parameter name is empty")

        arguments[param_name] = _coerce_scalar(value)

    leftover = RegexExpressions._PARAM_RE.sub("", body).strip()

    # Fallback: accept <arg_name>value</arg_name> if no <param> tags found
    if not arguments and body:
        for match in RegexExpressions._FALLBACK_TAG_RE.finditer(body):
            arguments[match.group(1)] = _coerce_scalar(match.group(2))
        leftover = RegexExpressions._FALLBACK_TAG_RE.sub("", body).strip()

    if "<param" in leftover:
        raise ValueError("Unclosed or malformed <param> tag inside function call")
    if leftover:
        raise ValueError(
            'Unexpected content in <function>; use <param name="...">value</param>'
        )

    return {
        "id": f"call_{uuid.uuid4().hex[:12]}",
        "name": name,
        "args": arguments,
        "type": "tool_call",
    }


def _coerce_scalar(value: str) -> Any:
    """Convert XML parameter text into Python scalars (int, float, bool, None, JSON)."""
    value = html.unescape(value.strip())
    if value in ("true", "false", "null") or (
        value and value[0] in "[{-0123456789"
    ):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            pass
    return value