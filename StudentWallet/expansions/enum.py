import enum


# ---- Event types stored in agent_events.event_type
class EventType(enum):
    USER_QUERY          = "user_query"
    MODEL_OUTPUT        = "model_output"            # every raw model reply (incl. tool calls)
    TOOL_CALL           = "tool_call"
    TOOL_RESULT         = "tool_result"
    ASSISTANT_RESPONSE  = "assistant_response"      # the final answer shown to the user
    BUDGET              = "budget"

