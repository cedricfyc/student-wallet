"""
Language model inference
"""
from StudentWallet.config import Settings
from llama_cpp import Llama


class LlamaCppChatModel:
    """Runs a local GGUF model through llama-cpp-python."""
    def __init__(self, settings: Settings) -> None:
        kwargs = {}
        if settings.chat_format:
            kwargs["chat_format"] = settings.chat_format
        self._llm = Llama(
            model_path=settings.model_path,
            temperature=settings.temperature,
            max_tokens=settings.max_new_tokens,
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
