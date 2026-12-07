"""The language model.

`ChatModel` is the tiny interface the rest of the project depends on:

    generate(messages) -> str        # one assistant reply
    count_tokens(text) -> int        # used by short-term memory

Implementations:
    LlamaCppChatModel   the real thing: your local MiniCPM5-1B GGUF file,
                        run with llama-cpp-python.
    ScriptedChatModel   returns pre-written replies. Used by the tests and by
                        `python -m studentwallet --demo` to exercise the whole
                        loop without a model file.

Want a different runtime (Ollama, vLLM, transformers)? Implement `ChatModel`
and pass it to `create_agent(model=...)`. Nothing else has to change.
"""

from __future__ import annotations

from typing import Protocol

from studentwallet.config import Settings


class ChatModel(Protocol):
    def generate(self, messages: list[dict[str, str]]) -> str: ...

    def count_tokens(self, text: str) -> int: ...


class LlamaCppChatModel:
    """Runs a local GGUF model through llama-cpp-python.

    The chat template stored inside the GGUF is used by default. If your GGUF
    has none (or a wrong one), set CHAT_FORMAT in .env (e.g. "chatml").
    """

    def __init__(self, settings: Settings) -> None:
        from llama_cpp import Llama  # imported lazily: heavy native dependency

        kwargs = {}
        if settings.chat_format:
            kwargs["chat_format"] = settings.chat_format
        self._llm = Llama(
            model_path=settings.model_path,
            n_ctx=settings.n_ctx,
            n_gpu_layers=settings.n_gpu_layers,
            verbose=False,
            **kwargs,
        )
        self._temperature = settings.temperature
        self._max_tokens = settings.max_new_tokens

    def generate(self, messages: list[dict[str, str]]) -> str:
        response = self._llm.create_chat_completion(
            messages=messages,
            temperature=self._temperature,
            max_tokens=self._max_tokens,
        )
        return response["choices"][0]["message"]["content"] or ""

    def count_tokens(self, text: str) -> int:
        return len(self._llm.tokenize(text.encode("utf-8"), add_bos=False))


class ScriptedChatModel:
    """Fake model that replays a fixed list of replies (then repeats the last).

    `calls` records every message list it was given, so tests can assert on
    what the agent actually sent to the model.
    """

    def __init__(self, replies: list[str]) -> None:
        if not replies:
            raise ValueError("ScriptedChatModel needs at least one reply")
        self._replies = list(replies)
        self._index = 0
        self.calls: list[list[dict[str, str]]] = []

    def generate(self, messages: list[dict[str, str]]) -> str:
        self.calls.append(messages)
        reply = self._replies[min(self._index, len(self._replies) - 1)]
        self._index += 1
        return reply

    def count_tokens(self, text: str) -> int:
        return len(text) // 4 + 1   # rough estimate, good enough for tests
