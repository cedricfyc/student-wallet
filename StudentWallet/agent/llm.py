"""Local GGUF language-model inference wrapper built on ``llama-cpp-python``."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from StudentWallet.common.config import Settings


def _to_chat_messages(messages: Sequence[BaseMessage]) -> list[dict[str, str]]:
    """Convert LangChain ``BaseMessage`` objects into OpenAI-style chat dicts."""
    converted: list[dict[str, str]] = []
    for message in messages:
        if isinstance(message, SystemMessage):
            role = "system"
        elif isinstance(message, HumanMessage):
            role = "user"
        elif isinstance(message, AIMessage):
            role = "assistant"
        elif isinstance(message, ToolMessage):
            role = "user"
        else:
            role = "user"
        converted.append({"role": role, "content": str(message.content)})
    return converted


class LlamaCppChatModel:
    """Runs a local GGUF model through ``llama_cpp.Llama`` with an ``invoke()`` method."""

    def __init__(self, settings: Settings) -> None:
        if not settings.model_path:
            raise ValueError("MODEL_PATH is required to load the local model")
        if not Path(settings.model_path).is_file():
            raise FileNotFoundError(
                f"MODEL_PATH does not point to a file: {settings.model_path}"
            )

        # Lazy import so tests with injected fake models do not require llama-cpp-python.
        from llama_cpp import Llama

        self.settings = settings
        kwargs: dict = {}
        if settings.chat_format:
            kwargs["chat_format"] = settings.chat_format

        # temperature and max_tokens are generation args passed to create_chat_completion(),
        # NOT Llama.__init__() constructor arguments.
        self.client = Llama(
            model_path=settings.model_path,
            n_ctx=settings.n_ctx,
            n_gpu_layers=settings.n_gpu_layers,
            verbose=False,
            **kwargs,
        )
        self.model = self.client

    def invoke(self, messages: Sequence[BaseMessage]) -> AIMessage:
        """Run chat completion and return the assistant reply as an ``AIMessage``."""
        result = self.client.create_chat_completion(
            messages=_to_chat_messages(messages),
            temperature=self.settings.temperature,
            max_tokens=self.settings.max_new_tokens,
        )
        content = result["choices"][0]["message"].get("content") or ""
        return AIMessage(content=content)

    def load_chat_model(self) -> "LlamaCppChatModel":
        return self

    def make_token_counter(self) -> Callable[[Sequence[BaseMessage]], int]:
        return make_token_counter(self)


def load_chat_model(settings: Settings) -> LlamaCppChatModel:
    """Factory used by ``create_agent()`` when no custom model is injected."""
    return LlamaCppChatModel(settings=settings)


def make_token_counter(model) -> Callable[[Sequence[BaseMessage]], int]:
    """Return ``counter(messages) -> int`` using the model's tokenizer when available."""
    client = getattr(model, "client", model)
    tokenise = getattr(client, "tokenize", None)

    def count_text(text: str) -> int:
        if callable(tokenise):
            return len(tokenise(text.encode("utf-8"), add_bos=False, special=True))
        # Deterministic fallback when running with mock or third-party chat models.
        return max(1, (len(text) + 3) // 4) if text else 0

    # Annotation matters: trim_messages inspects it to distinguish list vs message counters.
    def counter(messages: Sequence[BaseMessage]) -> int:
        return sum(count_text(str(m.content)) + 4 for m in messages)

    return counter