import enum
import regex as re


# ---- Event types stored in agent_events.event_type
class EventType(str, enum):
    USER_QUERY          = "user_query"
    MODEL_OUTPUT        = "model_output"            # every raw model reply (incl. tool calls)
    TOOL_CALL           = "tool_call"
    TOOL_RESULT         = "tool_result"
    ASSISTANT_RESPONSE  = "assistant_response"      # the final answer shown to the user
    BUDGET              = "budget"
    ERROR               = "error"


class ActionType(str, enum):
    LLM         = "llm"
    READ        = "read"            
    PLAN        = "plan"
    WRITE       = "write"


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

class ToolKind(str, enum):
    READ = "read"
    PLAN = "plan"
    WRITE = "write"

default_cost = {ToolKind.READ: 1, ToolKind.PLAN: 3, ToolKind.WRITE: 5}