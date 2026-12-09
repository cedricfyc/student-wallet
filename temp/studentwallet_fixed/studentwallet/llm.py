"""Local llama.cpp chat model + token counter.

If you already have your own llm.py, keep it and make sure it exports
`load_chat_model(settings)` and `make_token_counter(model)`.

Tools are NOT bound with `model.bind_tools()`: a small GGUF model is prompted to
emit <function> XML (see prompts.py) and xml_parser.py turns that into tool calls.
"""
from __future__ import annotations

from pathlib import Path
from typing import Sequence

from langchain_core.messages import BaseMessage

from studentwallet.config import Settings


def load_chat_model(settings: Settings):
    if not settings.model_path:
        raise ValueError("MODEL_PATH is required to load the local model")
    if not Path(settings.model_path).is_file():
        raise FileNotFoundError(f"MODEL_PATH does not point to a file: {settings.model_path}")

    from langchain_community.chat_models import ChatLlamaCpp

    extra = {"chat_format": settings.chat_format} if settings.chat_format else {}
    return ChatLlamaCpp(
        model_path=settings.model_path,
        n_ctx=settings.n_ctx,
        n_gpu_layers=settings.n_gpu_layers,
        temperature=settings.temperature,
        max_tokens=settings.max_new_tokens,
        verbose=False,
        model_kwargs=extra,
    )


def make_token_counter(model):
    """Return counter(messages) -> int, using the model's own tokenizer when possible."""
    client = getattr(model, "client", None)      # llama_cpp.Llama
    tokenize = getattr(client, "tokenize", None)

    def count_text(text: str) -> int:
        if tokenize is not None:
            return len(tokenize(text.encode("utf-8"), add_bos=False, special=True))
        return len(text) // 4 + 1                # fallback for fake models in tests

    # The annotation matters: trim_messages uses it to tell list- from message-counters.
    def counter(messages: Sequence[BaseMessage]) -> int:
        return sum(count_text(str(m.content)) + 4 for m in messages)

    return counter
