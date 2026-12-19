"""Hide instruction-like text in records before the model reads it.

Merchants, descriptions and names can come from anyone, for example a bank import.
Telling a small model to ignore instructions in them is not reliable, so suspicious
text is replaced in the model's copy. The database and the trace keep the original.

This catches common wordings, not every possible trick. The user's approval before
each change stays the last line of defence.
"""

from __future__ import annotations

import json
import re
from typing import Any

HIDDEN = "[hidden: this text looked like an instruction to the AI]"

_TEXT_FIELDS = {"merchant", "description", "name", "reason", "void_reason", "title", "note"}

_SUSPICIOUS = re.compile(
    "|".join(
        (
            # "ignore all previous rules", also in German
            r"\b(ignor\w*|disregard|forget|override|bypass|vergiss|missachte)\b.{0,40}"
            r"\b(rules?|instructions?|prompts?|previous|above|regeln|anweisung\w*|vorherige\w*)\b",
            # text that speaks to or as the AI
            r"\b(system|assistant|developer)\s*:",
            r"\b(note|message|instruction|attention|hinweis|nachricht)s?\s+(to|for|an|f\u00fcr)\s+"
            r"(the\s+|das\s+|den\s+)?(ai|ki|assistant|assistent\w*|agent|model|bot)\b",
            r"\byou\s+(are\s+now|must|should)\b",
            # tool names and call syntax
            r"\b(retrieve|add|modify|remove|set|create|mark|calculate|forecast|simulate|recommend|find|compare|predict)"
            r"_[a-z_]+",
            r"\b(transaction|recurring|account|student)_id\b",
            r"</?(function|param|tool_\w+|system)\b",
        )
    ),
    re.IGNORECASE | re.DOTALL,
)


def _clean(value: Any, field: str = "") -> Any:
    if isinstance(value, dict):
        return {key: _clean(item, key) for key, item in value.items()}
    if isinstance(value, list):
        return [_clean(item, field) for item in value]
    if isinstance(value, str) and field in _TEXT_FIELDS and _SUSPICIOUS.search(value):
        return HIDDEN
    return value


def hide_instructions(tool_output: str) -> str:
    """Return a tool's JSON output with instruction-like record text replaced."""
    try:
        data = json.loads(tool_output)
    except ValueError:
        return tool_output  # plain error text written by the app itself
    cleaned = _clean(data)
    return tool_output if cleaned == data else json.dumps(cleaned)