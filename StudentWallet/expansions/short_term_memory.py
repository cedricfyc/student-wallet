
from dataclasses import dataclass
from typing import Callable


# ============================================================== short-term memory
@dataclass
class ShortTermMessage:
    role:           str
    content:        str
    tokens:         int
    turn_start:     bool    # True for a real user query (a boundary we can trim at)


class ShortTermMemory:
    """The context window: system prompt + as many recent messages as fit."""

    def __init__(self,
                  system_prompt: str,
                    max_tokens: int,
                      count_tokens: Callable[[str], int]) -> None:
        self.system = ShortTermMessage(role="system", content=system_prompt, tokens=count_tokens(system_prompt), turn_start=False)
        self.history: list[ShortTermMessage] = []
        self.max_tokens = max_tokens
        self.count = count_tokens

    def add(self, role: str, content: str, turn_start: bool=False) -> None:
        self.history.append(ShortTermMessage(role, content, self.count(content) + 4, turn_start))
        self._trim()

    def messages(self) -> list[dict[str, str]]:
        """Messages in the format expected by the chat model."""
        return [{"role": m.role, "content": m.content} for m in [self.system, *self.history]]
    
    def total_tokens(self) -> int:
        """Returns total_tokens used across the session"""
        return self.system.tokens + sum(m.tokens for m in self.history)

    def _trim(self) -> None:
        """Drop the oldest whole turns until everything fits."""
        while self.total_tokens() > self.max_tokens and len(self.history) > 1:
            next_turn = next(
                (i for i in range(1, len(self.history)) if self.history[i].turn_start),
                None,
            )
            if next_turn is None:
                # Only one (very long) turn is left: drop its oldest message.
                self.history.pop(0)
            else:
                del self.history[:next_turn]