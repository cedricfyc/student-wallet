import json

def _execute(self, name: str, arguments: dict) -> tuple[str, dict]:
    """Run one tool and convert ANY outcome into a (status, payload) pair.

    Tool problems must never crash the agent; the model gets the error
    text and can explain it to the student or try again.
    """
    try:
        result = self.rt.registry.execute(name, arguments, self.rt.tool_defaults())
        return "ok", {"result": result}
    except ToolError as error:
        return "error", {"error": str(error)}
    except NotImplementedError:
        return "error", {"error": f"tool '{name}' is not implemented yet"}
    except Exception as error:  # bug or DB failure inside the tool
        return "error", {"error": f"{type(error).__name__}: {error}"}


def _reply(self, turn_id: str, name: str, status: str, payload: dict) -> None:
    """Log a tool outcome and put it into the model's context (truncated)."""
    text = json.dumps(obj={"status": status, **payload}, default=str, ensure_ascii=False)
    limit = self.rt.settings.tool_result_max_chars
    if len(text) > limit:
        text = text[:limit] + f"... [truncated, {len(text) - limit} more characters]"
    self.rt.memory.record_tool_result(turn_id, name, status, text)