
"""Parse model output into XML function calls.

Expected format:

    <function name="retrieve_todays_expenses">
        <param name="account_id">1</param>
    </function>

Supports:
    - Multiple function calls in one response.
    - Missing closing </function> tag.
    - Removal of <think>...</think> blocks.
    - Scalar conversion: int, float, bool, null.
    - XML entity decoding.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from typing import Any


# Match function blocks. Closing tag is optional for interrupted generation.
_FUNCTION_RE = re.compile(
    r'<function\b([^>]*)>(.*?)(?:</function>|$)',
    re.DOTALL
)

# Extract function name from opening tag.
_NAME_RE = re.compile(
    r'\bname\s*=\s*["\']([^"\']+)["\']'
)

# Extract individual parameters.
_PARAM_RE = re.compile(
    r'<param\b([^>]*)>(.*?)</param\s*>',
    re.DOTALL
)

# Extract parameter names.
_PARAM_NAME_RE = re.compile(
    r'\bname\s*=\s*["\']([^"\']+)["\']'
)

# Remove reasoning blocks.
_THINK_RE = re.compile(
    r'<think>.*?</think>',
    re.DOTALL
)


@dataclass
class ToolCall:
    """One requested function invocation."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParseResult:
    """Result of parsing one model response."""

    calls: list[ToolCall]
    text: str
    errors: list[str]


def strip_thinking(text: str) -> str:
    """Remove model reasoning before parsing or displaying output."""

    # Handle generation templates that pre-fill <think>.
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]

    return _THINK_RE.sub("", text).strip()


def parse_tool_calls(text: str) -> ParseResult:
    """Extract all XML function calls from model output."""

    text = strip_thinking(text)

    calls: list[ToolCall] = []
    errors: list[str] = []

    for match in _FUNCTION_RE.finditer(text):
        body = match.group(2).strip()

        try:
            calls.append(_parse_function(match.group(1), body))
        except ValueError as exc:
            errors.append(f"{exc}: {body[:120]!r}")

    # Remove function calls from user-visible response.
    remaining = _FUNCTION_RE.sub("", text).strip()

    return ParseResult(
        calls=calls,
        text=remaining,
        errors=errors,
    )


def _parse_function(attributes: str, body: str) -> ToolCall:
    """Parse one function block."""

    name_match = _NAME_RE.search(attributes)

    if not name_match:
        raise ValueError("Function is missing its name attribute")

    name = name_match.group(1).strip()

    if not name:
        raise ValueError("Function name is empty")

    arguments: dict[str, Any] = {}

    for match in _PARAM_RE.finditer(body):
        attributes = match.group(1)
        value = match.group(2)

        param_match = _PARAM_NAME_RE.search(attributes)

        if not param_match:
            raise ValueError("Parameter is missing its name attribute")

        param_name = param_match.group(1).strip()

        if not param_name:
            raise ValueError("Parameter name is empty")

        arguments[param_name] = _coerce_scalar(value)

    return ToolCall(
        name=name,
        arguments=arguments,
    )


def _coerce_scalar(value: str) -> Any:
    """Convert XML parameter text into Python scalar types."""

    value = html.unescape(value.strip())

    # Convert JSON-compatible scalars.
    if value in ("true", "false", "null") or (
        value and value[0] in '[{-0123456789'
    ):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            pass

    # Preserve ordinary strings.
    return value
