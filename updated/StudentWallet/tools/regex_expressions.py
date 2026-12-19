"""Compiled regular expressions for parsing XML tool calls and reasoning blocks."""

import re


class RegexExpressions:
    """Shared compiled patterns used by ``xml_parser.py``."""

    # Match <function ...>...</function> blocks (closing tag optional on truncation).
    _FUNCTION_RE = re.compile(
        r"<function\b([^>]*)>(.*?)(?:</function>|$)",
        re.DOTALL,
    )

    _FALLBACK_TAG_RE = re.compile(
        r"<([a-zA-Z_][\w-]*)\s*>(.*?)</\1\s*>",
        re.DOTALL,
    )

    # Match self-closing <function name="..." /> blocks.
    _SELF_CLOSING_FUNCTION_RE = re.compile(
        r"<function\b([^>]*)/\s*>",
        re.DOTALL,
    )

    # Extract function name from the opening tag attributes.
    _NAME_RE = re.compile(
        r'\bname\s*=\s*["\']([^"\']+)["\']'
    )

    # Extract individual <param name="...">value</param> entries.
    _PARAM_RE = re.compile(
        r"<param\b([^>]*)>(.*?)</param\s*>",
        re.DOTALL,
    )

    # Extract parameter name from a <param ...> opening tag.
    _PARAM_NAME_RE = re.compile(
        r'\bname\s*=\s*["\']([^"\']+)["\']'
    )

    # Match <think>...</think> reasoning blocks.
    _THINK_RE = re.compile(
        r"<think>.*?</think>",
        re.DOTALL,
    )