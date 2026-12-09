from enum import Enum
import regex as re


class RegexExpressions:
    """Useful Regex Expressions for different processes e.g. remove thinking clauses, extract data from XML, etc."""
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

class ToolKind(str, Enum):
    READ = "read"
    PLAN = "plan"
    WRITE = "write"

default_cost = {ToolKind.READ: 1, ToolKind.PLAN: 3, ToolKind.WRITE: 5}