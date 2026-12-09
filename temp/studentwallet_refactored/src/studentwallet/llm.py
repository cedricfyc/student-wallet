"""The language model = a standard LangChain chat model.

Any BaseChatModel works (ChatOllama, ChatOpenAI-compatible vLLM, ...).
Tests: langchain_core.language_models.fake_chat_models.GenericFakeChatModel(
           messages=iter([AIMessage("<function name=...>...</function>"), AIMessage("done")]))
"""

from __future__ import annotations

from studentwallet.config import Settings


def build_chat_model(settings: Settings):
    from langchain_community.chat_models import ChatLlamaCpp   # llama-cpp-python wrapper

    kwargs = {"chat_format": settings.chat_format} if settings.chat_format else {}
    return ChatLlamaCpp(
        model_path=settings.model_path,
        n_ctx=settings.n_ctx,
        n_gpu_layers=settings.n_gpu_layers,
        temperature=settings.temperature,
        max_tokens=settings.max_new_tokens,
        verbose=False,
        **kwargs,
    )


def make_token_counter(model):
    """Token counter for `trim_messages` (uses the GGUF tokenizer when available)."""
    client = getattr(model, "client", None)
    count = (lambda t: len(client.tokenize(t.encode("utf-8"), add_bos=False))) if client \
        else (lambda t: len(t) // 4 + 1)
    return lambda messages: sum(count(str(m.content)) + 4 for m in messages)
