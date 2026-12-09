"""
Language model inference
"""
from pathlib import Path
from llama_cpp import Llama
from typing import Sequence
from langchain_core.messages import BaseMessage

from StudentWallet.config import Settings


class LlamaCppChatModel:
    """Runs a local GGUF model through llama-cpp-python."""
    def __init__(self, settings: Settings) -> None:
        # Raise error for file parsing
        if not settings.model_path:
            raise ValueError("MODEL_PATH is required to load the local model")
        if not Path(settings.model_path).is_file():
            raise FileNotFoundError(f"MODEL_PATH does not point to a file: {settings.model_path}")

        # Extract custom configurations
        kwargs = {}
        if settings.chat_format:
            kwargs["chat_format"] = settings.chat_format
        self.model = Llama(
            model_path=settings.model_path,
            temperature=settings.temperature,
            max_tokens=settings.max_new_tokens,
            verbose=False,
            **kwargs,
        )

    def load_chat_model(self):
        return self.model

    def make_token_counter(self):
        """Return counter(messages) -> int, using the model's own tokenizer when possible."""
        client = getattr(self.model, "client", None)      # llama_cpp.Llama
        tokenise = getattr(client, "tokenize", None)

        def count_text(text: str) -> int:
            if tokenise is not None:
                return len(tokenise(text.encode("utf-8"), add_bos=False, special=True))

        # The annotation matters: trim_messages uses it to tell list- from message-counters.
        def counter(messages: Sequence[BaseMessage]) -> int:
            return sum(count_text(str(m.content)) + 4 for m in messages)

        return counter
