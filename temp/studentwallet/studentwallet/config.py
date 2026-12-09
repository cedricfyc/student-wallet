"""Central configuration.

Every tunable value lives here and can be overridden with an environment
variable (or a `.env` file, if python-dotenv is installed). See `.env.example`
for the full list. Nothing else in the code base reads os.environ directly, so
this is the only file you need to look at to know what is configurable.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

try:  # python-dotenv is optional; it just loads a local .env file.
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass


def _get(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    """Immutable bundle of all settings. Build it with `Settings.from_env()`."""

    # --- Infrastructure -----------------------------------------------------
    database_url: str          # PostgreSQL DSN
    model_path: str            # path to the local MiniCPM5-1B .gguf file
    n_ctx: int                 # context window the model is loaded with
    n_gpu_layers: int          # layers offloaded to GPU (0 = CPU only, -1 = all)
    chat_format: str           # llama-cpp chat format; "" = use the GGUF's template
    temperature: float         # sampling temperature (keep low for tool calling)
    max_new_tokens: int        # max tokens generated per model call

    # --- Student defaults (injected into prompts and tool calls) ------------
    timezone: str              # e.g. Europe/Berlin
    currency: str              # ISO 4217 code, e.g. EUR
    student_id: int
    account_id: int

    # --- Agent budget (see budget_obsolete.py) ---------------------------------------
    turn_budget: int           # max credits the agent may spend per user query
    session_budget: int        # max credits per CLI session
    max_steps_per_turn: int    # max model calls per user query (loop guard)
    max_writes_per_turn: int   # max write-tool calls per user query
    llm_call_cost: int         # credits charged for each model call

    # --- Memory -------------------------------------------------------------
    tool_result_max_chars: int  # tool output is truncated to this before
                                # being put into the model's context

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=_get(
                "DATABASE_URL",
                "postgresql://postgres:postgres@localhost:5432/studentwallet",
            ),
            model_path=_get("MODEL_PATH", "./models/MiniCPM5-1B.gguf"),
            n_ctx=int(_get("N_CTX", "8192")),
            n_gpu_layers=int(_get("N_GPU_LAYERS", "0")),
            chat_format=_get("CHAT_FORMAT", ""),
            temperature=float(_get("TEMPERATURE", "0.1")),
            max_new_tokens=int(_get("MAX_NEW_TOKENS", "512")),
            timezone=_get("TIMEZONE", "Europe/Berlin"),
            currency=_get("CURRENCY", "EUR"),
            student_id=int(_get("STUDENT_ID", "1")),
            account_id=int(_get("ACCOUNT_ID", "1")),
            turn_budget=int(_get("TURN_BUDGET", "30")),
            session_budget=int(_get("SESSION_BUDGET", "300")),
            max_steps_per_turn=int(_get("MAX_STEPS_PER_TURN", "8")),
            max_writes_per_turn=int(_get("MAX_WRITES_PER_TURN", "3")),
            llm_call_cost=int(_get("LLM_CALL_COST", "1")),
            tool_result_max_chars=int(_get("TOOL_RESULT_MAX_CHARS", "4000")),
        )
