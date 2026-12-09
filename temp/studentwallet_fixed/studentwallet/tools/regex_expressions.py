import re


class RegexExpressions:
    """Regex helpers: strip reasoning blocks, extract XML function calls."""

    # One function block. Handles:
    #   <function name="x">...</function>      normal
    #   <function name="x">...                 closing tag missing (ends at the next
    #                                          <function or the end of the text)
    #   <function name="x"/>                   self-closing, no parameters
    _FUNCTION_RE = re.compile(
        r'<function\b([^>]*?)(?:/>|>(.*?)(?:</function\s*>|(?=<function\b)|\Z))',
        re.DOTALL,
    )

    _NAME_RE = re.compile(r'\bname\s*=\s*["\']([^"\']+)["\']')

    _PARAM_RE = re.compile(r'<param\b([^>]*)>(.*?)</param\s*>', re.DOTALL)

    _PARAM_NAME_RE = re.compile(r'\bname\s*=\s*["\']([^"\']+)["\']')

    _THINK_RE = re.compile(r'<think>.*?</think>', re.DOTALL)
