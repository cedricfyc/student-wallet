import json


def reply(self, turn_id: str, name: str, status: str, payload: dict) -> None:
    """Log a tool outcome and put it into the model's context (truncated)."""
    text = json.dumps(obj={"status": status, **payload}, default=str, ensure_ascii=False)
    limit = self.rt.settings.tool_result_max_chars
    if len(text) > limit:
        text = text[:limit] + f"... [truncated, {len(text) - limit} more characters]"
    self.rt.memory.record_tool_result(turn_id, name, status, text)