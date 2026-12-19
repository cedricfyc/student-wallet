"""Local GGUF language-model inference wrapper built on llama-cpp-python."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any, Callable, Sequence

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    SystemMessage,
)

from StudentWallet.common.config import Settings


def _content_to_text(content: Any) -> str:
    """Flatten LangChain message content (str or list of content blocks) to text."""

    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts: list[str] = []

        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))

        return "".join(parts)

    return str(content)


def _strip_reasoning(text: str) -> str:
    """Drop Qwen-style reasoning, keeping only the final answer."""

    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]

    return text.strip()


def _to_chat_messages(
    messages: Sequence[BaseMessage],
) -> list[dict[str, str]]:
    """Convert LangChain messages into llama-cpp chat dictionaries."""

    converted: list[dict[str, str]] = []

    for message in messages:
        text = _content_to_text(message.content)

        if isinstance(message, SystemMessage):
            role = "system"
        elif isinstance(message, AIMessage):
            role = "assistant"
        else:
            # HumanMessage, ToolMessage and other messages become user input.
            role = "user"

        if converted and role == "user" and converted[-1]["role"] == "user":
            converted[-1]["content"] += "\n\n" + text
        else:
            converted.append({
                "role": role,
                "content": text,
            })

    return converted


class LlamaCppChatModel:
    """Run a local GGUF model through llama_cpp.Llama."""

    def __init__(self, settings: Settings) -> None:
        if not settings.model_path:
            raise ValueError("MODEL_PATH is required to load the local model")

        if not Path(settings.model_path).is_file():
            raise FileNotFoundError(
                f"MODEL_PATH does not point to a file: {settings.model_path}"
            )

        # Lazy import so tests with injected fake models do not require
        # llama-cpp-python.
        from llama_cpp import Llama

        self.settings = settings

        kwargs: dict[str, Any] = {
            "n_batch": 512,
            "n_threads": max(1, (os.cpu_count() or 4) // 2),
        }
        if settings.chat_format:
            kwargs["chat_format"] = settings.chat_format

        self.client = Llama(
            model_path=settings.model_path,
            n_ctx=settings.n_ctx,
            n_gpu_layers=settings.n_gpu_layers,
            verbose=settings.verbose,
            **kwargs,
        )

        self.model = self.client

        # A single Llama instance is not safe for concurrent generation.
        self._lock = threading.Lock()

    def invoke(
        self,
        messages: Sequence[BaseMessage],
        config: Any = None,
        **kwargs: Any,
    ) -> AIMessage:
        """Generate assistant response and return it as an AIMessage."""

        with self._lock:
            chat_kwargs: dict[str, Any] = {
                "messages": _to_chat_messages(messages),
                "temperature": self.settings.temperature,
                "max_tokens": self.settings.max_new_tokens,
                "stream": False,
            }
            if not self.settings.enable_thinking:
                chat_kwargs["chat_template_kwargs"] = {"enable_thinking": False}
            try:
                result = self.client.create_chat_completion(**chat_kwargs)
            except TypeError:
                # Fallback for older llama-cpp-python without chat_template_kwargs
                chat_kwargs.pop("chat_template_kwargs", None)
                result = self.client.create_chat_completion(**chat_kwargs)

        # Avoid llama_cpp response TypedDict imports and runtime casts.
        choices = result.get("choices", [])

        if not choices:
            raise RuntimeError(
                f"llama-cpp returned no completion choices: {result!r}"
            )

        response_message = choices[0].get("message", {})
        content = response_message.get("content") or ""

        if not isinstance(content, str):
            content = _content_to_text(content)

        # Keep the real token counts; hidden reasoning is included in them.
        tokens = result.get("usage") or {}
        prompt_tokens = int(tokens.get("prompt_tokens") or 0)
        completion_tokens = int(tokens.get("completion_tokens") or 0)
        return AIMessage(
            content=_strip_reasoning(content),
            usage_metadata={
                "input_tokens": prompt_tokens,
                "output_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            }
            if prompt_tokens
            else None,
        )

    def load_chat_model(self) -> LlamaCppChatModel:
        return self

    def make_token_counter(
        self,
    ) -> Callable[[Sequence[BaseMessage]], int]:
        return make_token_counter(self)


def load_chat_model(settings: Settings) -> LlamaCppChatModel:
    """Factory used by create_agent() when no custom model is injected."""

    return LlamaCppChatModel(settings=settings)


def make_token_counter(
    model: Any,
) -> Callable[[Sequence[BaseMessage]], int]:
    """Return counter(messages) -> int using model tokenizer when available."""

    client = getattr(model, "client", model)

    raw_tokenize = getattr(client, "tokenize", None)

    tokenize: Callable[..., list[int]] | None = (
        raw_tokenize if callable(raw_tokenize) else None
    )

    def count_text(text: str) -> int:
        if not text:
            return 0

        if tokenize is not None:
            tokens = tokenize(
                text.encode("utf-8"),
                add_bos=False,
                special=True,
            )
            return len(tokens)

        # Deterministic fallback for mock and third-party models.
        return max(1, (len(text) + 3) // 4)

    # trim_messages inspects annotation to distinguish
    # list counters from message counters.
    def counter(messages: Sequence[BaseMessage]) -> int:
        return sum(
            count_text(_content_to_text(message.content)) + 4
            for message in messages
        )

    return counter