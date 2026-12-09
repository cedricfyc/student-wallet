"""Parse the 1B model's XML function calls into LangChain tool calls.

Still needed: a 1B GGUF has no native tool-call API. If your chat template does
support tool calls, delete this file and use ChatLlamaCpp(...).bind_tools(tools).

Expected format:
    <function name="retrieve_todays_expenses">
        <param name="as_of">2026-01-01</param>
    </function>
"""

from __future__ import annotations

import html
import json
import re
import uuid
from dataclasses import dataclass

from langchain_core.messages import ToolCall, tool_call

_FUNCTION_RE = re.compile(r'<function\b([^>]*)>(.*?)(?:</function>|$)', re.DOTALL)
_NAME_RE = re.compile(r'\bname\s*=\s*["\']([^"\']+)["\']')
_PARAM_RE = re.compile(r'<param\b([^>]*)>(.*?)</param\s*>', re.DOTALL)
_THINK_RE = re.compile(r'<think>.*?</think>', re.DOTALL)


@dataclass
class ParseResult:
    calls: list[ToolCall]
    text: str          # reply without the function blocks
    raw: str           # reply without <think>, function blocks kept
    errors: list[str]


def strip_thinking(text: str) -> str:
    if "</think>" in text:                       # templates that pre-fill <think>
        text = text.rsplit("</think>", 1)[1]
    return _THINK_RE.sub("", text).strip()


def parse_tool_calls(text: str) -> ParseResult:
    raw = strip_thinking(text)
    calls, errors = [], []
    for m in _FUNCTION_RE.finditer(raw):
        try:
            calls.append(_parse_function(m.group(1), m.group(2)))
        except ValueError as exc:
            errors.append(f"{exc}: {m.group(2).strip()[:120]!r}")
    return ParseResult(calls, _FUNCTION_RE.sub("", raw).strip(), raw, errors)


def _parse_function(attributes: str, body: str) -> ToolCall:
    name_match = _NAME_RE.search(attributes)
    if not name_match or not name_match.group(1).strip():
        raise ValueError("Function is missing its name attribute")
    args = {}
    for p in _PARAM_RE.finditer(body):
        pname = _NAME_RE.search(p.group(1))
        if not pname or not pname.group(1).strip():
            raise ValueError("Parameter is missing its name attribute")
        args[pname.group(1).strip()] = _scalar(p.group(2))
    return tool_call(name=name_match.group(1).strip(), args=args, id=f"call_{uuid.uuid4().hex[:8]}")


def _scalar(value: str):
    value = html.unescape(value.strip())
    if value in ("true", "false", "null") or (value and value[0] in '[{-0123456789'):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            pass
    return value
