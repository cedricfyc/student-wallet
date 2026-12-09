import enum


# ---- Event types stored in agent_events.event_type
class EventType(str, enum):
    USER_QUERY          = "user_query"
    MODEL_OUTPUT        = "model_output"            # every raw model reply (incl. tool calls)
    TOOL_CALL           = "tool_call"
    TOOL_RESULT         = "tool_result"
    ASSISTANT_RESPONSE  = "assistant_response"      # the final answer shown to the user
    BUDGET              = "budget"


# ---- Type of action. Tool kinds match ToolKind in tools/registry.py;
# LLM is for model calls.
class ActionType(str, enum):
    LLM = "llm"
    READ = "read"
    PLAN = "plan"
    WRITE = "write"
