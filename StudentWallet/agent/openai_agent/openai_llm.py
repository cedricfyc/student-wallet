"""Optional OpenAI API chat model wrapper built on langchain-openai."""

from __future__ import annotations

from typing import Any, Callable, Sequence

from langchain_core.messages import BaseMessage

from StudentWallet.common.config import Settings
from StudentWallet.common.openai_config import OpenAISettings


def _content_to_text(content: Any) -> str:
    """Flatten str or Responses API content block lists to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in ("text", "output_text"):
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return str(content)


class OpenAIChatModel:
    """Run OpenAI API models through langchain_openai.ChatOpenAI."""

    def __init__(self, openai_settings: OpenAISettings) -> None:
        from langchain_openai import ChatOpenAI

        self.openai_settings = openai_settings

        kwargs: dict[str, Any] = {
            "model": openai_settings.model,
            "api_key": openai_settings.api_key,
            "reasoning_effort": openai_settings.reasoning_effort,
            "max_tokens": openai_settings.max_tokens,
            "timeout": openai_settings.timeout,
            "max_retries": openai_settings.max_retries,
        }
        # Temperature is already set to None if reasoning is not None
        if (openai_settings.temperature is not None):
            kwargs["temperature"] = openai_settings.temperature
        if openai_settings.base_url:
            kwargs["base_url"] = openai_settings.base_url
        if openai_settings.use_responses_api is not None:
            kwargs["use_responses_api"] = openai_settings.use_responses_api

        self.client = ChatOpenAI(**kwargs)

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Any:
        """Bind LangChain tools for native OpenAI tool calling."""
        return self.client.bind_tools(list(tools), **kwargs)

    def invoke(
        self,
        messages: Sequence[BaseMessage],
        config: Any = None,
        **kwargs: Any,
    ) -> Any:
        return self.client.invoke(messages, config=config, **kwargs)

    def make_token_counter(self) -> Callable[[Sequence[BaseMessage]], int]:
        """Return token counter compatible with langchain_core trim_messages."""
        try:
            import tiktoken

            try:
                enc = tiktoken.encoding_for_model(self.openai_settings.model)
            except KeyError:
                enc = tiktoken.get_encoding("o200k_base")

            def count_text(text: str) -> int:
                return len(enc.encode(text)) if text else 0

        except ImportError:

            def count_text(text: str) -> int:
                return max(1, (len(text) + 3) // 4) if text else 0

        def counter(messages: Sequence[BaseMessage]) -> int:
            return sum(
                count_text(_content_to_text(m.content)) + 4 for m in messages
            )

        return counter


def load_openai_chat_model(settings: Settings) -> OpenAIChatModel:
    """Factory used by create_agent() when LLM_PROVIDER=openai."""
    openai_settings = OpenAISettings.from_env_file(settings.openai_env_file)
    return OpenAIChatModel(openai_settings=openai_settings)