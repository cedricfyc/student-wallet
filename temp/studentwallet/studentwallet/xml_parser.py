"""Parse the model's raw output into tool calls.

IMPORTANT - ADAPT THIS TO YOUR FINE-TUNE
----------------------------------------
I do not know the exact XML layout MiniCPM5-1B was fine-tuned on, so this
parser accepts the two most common layouts. If your model emits something
else, change ONLY this file (and the example in prompts.py). The rest of the
project only sees `ToolCall` objects.

Accepted layout A - JSON inside the tag (Hermes / Qwen style):

    <tool_call>
    {"name": "retrieve_todays_expenses", "arguments": {"account_id": 1}}
    </tool_call>

Accepted layout B - pure XML:

    <tool_call>
    <name>add_expense</name>
    <arguments>
      <account_id>1</account_id>
      <amount>12.50</amount>
      <category>Food</category>
    </arguments>
    </tool_call>

Robustness rules (small models are sloppy, so we are forgiving):
    * several <tool_call> blocks in one reply are all returned, in order;
    * a missing closing </tool_call> (generation stopped early) is tolerated;
    * <think>...</think> reasoning is removed before parsing;
    * XML text values such as "12.50" or "true" are converted to numbers /
      booleans. The tool registry later coerces them again to the exact type
      declared on the tool function, so a string "42" becomes int 42 where needed.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from typing import Any

# DOTALL so '.' spans newlines. The closing tag is optional (see above).
_CALL_RE = re.compile(r"<tool_call>(.*?)(?:</tool_call>|$)", re.DOTALL)
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_ELEMENT_RE = re.compile(r"<([A-Za-z_][\w\-]*)>(.*?)</\1>", re.DOTALL)
_NAME_RE = re.compile(r"<name>(.*?)</name>", re.DOTALL)
_ARGS_RE = re.compile(r"<arguments>(.*?)</arguments>", re.DOTALL)


@dataclass
class ToolCall:
    """One requested tool invocation."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParseResult:
    """Outcome of parsing one model reply."""

    calls: list[ToolCall]   # valid tool calls found (may be empty)
    text: str               # the reply with <tool_call> blocks removed
    errors: list[str]       # human-readable problems (malformed calls)


def strip_thinking(text: str) -> str:
    """Remove <think> reasoning so it is neither parsed nor shown to the user."""
    if "</think>" in text:
        # Some templates pre-fill the opening <think>, so only the closing tag
        # is present. Everything before the last closing tag is reasoning.
        text = text.rsplit("</think>", 1)[1]
    return _THINK_RE.sub("", text).strip()


def parse_tool_calls(text: str) -> ParseResult:
    """Extract every <tool_call> block from `text`."""
    calls: list[ToolCall] = []
    errors: list[str] = []

    for match in _CALL_RE.finditer(text):
        body = match.group(1).strip()
        try:
            calls.append(_parse_block(body))
        except ValueError as exc:
            errors.append(f"{exc} (in: {body[:120]!r})")

    remaining = _CALL_RE.sub("", text).strip()
    return ParseResult(calls=calls, text=remaining, errors=errors)


# --------------------------------------------------------------------- helpers
def _parse_block(body: str) -> ToolCall:
    """Parse the inside of one <tool_call> block (layout A or B)."""
    if not body:
        raise ValueError("empty tool call")
    if body.startswith("{"):
        return _parse_json_block(body)
    return _parse_xml_block(body)


def _parse_json_block(body: str) -> ToolCall:
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in tool call: {exc.msg}") from exc
    if not isinstance(data, dict) or not data.get("name"):
        raise ValueError("tool call JSON needs a 'name'")
    args = data.get("arguments", data.get("parameters", {}))
    if isinstance(args, str):  # some models double-encode the arguments
        try:
            args = json.loads(args)
        except json.JSONDecodeError as exc:
            raise ValueError("'arguments' is not valid JSON") from exc
    if not isinstance(args, dict):
        raise ValueError("'arguments' must be an object")
    return ToolCall(name=str(data["name"]).strip(), arguments=args)


def _parse_xml_block(body: str) -> ToolCall:
    name_match = _NAME_RE.search(body)
    if not name_match or not name_match.group(1).strip():
        raise ValueError("tool call has no <name>")
    name = name_match.group(1).strip()

    args_match = _ARGS_RE.search(body)
    if args_match:
        args_xml = args_match.group(1)
    else:  # tolerate arguments placed directly next to <name>
        args_xml = _NAME_RE.sub("", body, count=1)
    return ToolCall(name=name, arguments=_parse_elements(args_xml))


def _parse_elements(xml: str) -> dict[str, Any]:
    """Turn `<a>1</a><b><x>2</x></b>` into {"a": 1, "b": {"x": 2}}."""
    result: dict[str, Any] = {}
    for key, value in _ELEMENT_RE.findall(xml):
        nested = _parse_elements(value) if "<" in value else {}
        result[key] = nested if nested else _coerce_scalar(value)
    return result


def _coerce_scalar(text: str) -> Any:
    """Best-effort conversion of an XML text value to int/float/bool/None/list."""
    value = html.unescape(text.strip())
    if value and (value[0] in '[{-0123456789' or value in ("true", "false", "null")):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            pass  # e.g. a date like 2026-12-07 stays a string
    return value
