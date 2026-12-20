"""Application configuration and trusted per-run execution context.

``Settings`` holds process-wide configuration loaded from environment variables.
``Context`` holds trusted runtime values injected into LangGraph nodes and tools.
``BudgetPolicy`` remains a separate object because it owns action-limit semantics.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

from StudentWallet.expansions.budget import BudgetPolicy

# Existing shell/container environment variables take precedence over .env.
load_dotenv()


def _env_bool(name: str, default: bool=False) -> bool:
    """Parse a boolean environment variable and validate its allowed range."""
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    lowered = raw.strip().lower()
    if lowered in ("true", "1", "yes"):
        return True
    if lowered in ("false", "0", "no"):
        return False
    raise ValueError(f"{name} must be True or False; received {raw!r}")


def _env_int(
    name: str,
    default: int,
    *,
    minimum: int | None = None,
    allow_negative: bool = False,
) -> int:
    """Parse an integer environment variable and validate its allowed range."""
    raw = os.getenv(name)
    try:
        value = default if raw is None or raw.strip() == "" else int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer; received {raw!r}") from exc

    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    if not allow_negative and minimum is None and value < 0:
        raise ValueError(f"{name} must be >= 0")
    return value


def _env_float(name: str, default: float, *, minimum: float = 0.0) -> float:
    """Parse a floating-point environment variable and reject invalid values."""
    raw = os.getenv(name)
    try:
        value = default if raw is None or raw.strip() == "" else float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number; received {raw!r}") from exc

    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _optional_account_id() -> int | None:
    """Read optional positive account identifier used by account-scoped finance tools."""
    raw = os.getenv("ACCOUNT_ID", "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("ACCOUNT_ID must be an integer") from exc
    if value <= 0:
        raise ValueError("ACCOUNT_ID must be a positive integer")
    return value


@dataclass(frozen=True)
class Settings:
    """Immutable application settings.

    ``create_agent()`` validates them
    when the corresponding real service is requested.
    """
    student_id: str
    database_url: str | None = None
    model_path: str | None = None

    # Financial/account context. Account ID is trusted configuration, never
    # a model-generated tool argument. Currency is an ISO 4217 code.
    account_id: int | None = None
    default_currency: str = "EUR"
    timezone: str = "UTC"

    # Local GGUF model configuration (used by LlamaCppChatModel).
    chat_format: str | None = None
    n_ctx: int = 8192
    n_gpu_layers: int = -1
    temperature: float = 0.1
    max_new_tokens: int = 1024

    # Agent output truncation and action-budget limits.
    tool_result_max_chars: int = 4000
    turn_budget: int = 30
    session_budget: int = 300
    max_steps_per_turn: int = 8
    max_writes_per_turn: int = 3
    llm_call_cost: int = 1
    max_tokens_per_turn: int = 100_000
    max_tokens_per_session: int = 1_000_000
    # read_tool_cost: int = 1
    # plan_tool_cost: int = 3
    # write_tool_cost: int = 5
    enable_thinking: bool = False
    verbose: bool = False
    llm_provider: str = "local"
    openai_env_file: str = "openai_api.env"

    @classmethod
    def from_env(cls) -> "Settings":
        """Load and validate settings from the process environment and ``.env``."""
        student_id = os.getenv("STUDENT_ID", "").strip()
        if not student_id:
            raise ValueError("STUDENT_ID is required")

        database_url = os.getenv("DATABASE_URL", "").strip() or None
        model_path_raw = os.getenv("MODEL_PATH", "").strip()
        model_path = (
            str(Path(model_path_raw).expanduser().resolve())
            if model_path_raw else None
        )

        currency = os.getenv("DEFAULT_CURRENCY", "EUR").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("DEFAULT_CURRENCY must be a 3-letter ISO 4217 code")

        timezone_name = os.getenv("TIMEZONE", "UTC").strip()
        try:
            ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(
                f"TIMEZONE is not a recognized IANA timezone: {timezone_name}"
            ) from exc

        n_gpu_layers_raw = os.getenv("N_GPU_LAYERS", "-1").strip()
        try:
            n_gpu_layers = int(n_gpu_layers_raw)
        except ValueError as exc:
            raise ValueError(
                "N_GPU_LAYERS must be an integer (-1 means all layers)"
            ) from exc
        if n_gpu_layers < -1:
            raise ValueError("N_GPU_LAYERS must be -1 or greater")

        llm_provider = os.getenv("LLM_PROVIDER", "local").strip().lower()
        if llm_provider not in ("local", "openai"):
            raise ValueError("LLM_PROVIDER must be 'local' or 'openai'")
        openai_env_file = os.getenv("OPENAI_ENV_FILE", "openai_api.env").strip() or "openai_api.env"

        return cls(
            student_id=student_id,
            database_url=database_url,
            model_path=model_path,
            account_id=_optional_account_id(),
            default_currency=currency,
            timezone=timezone_name,
            chat_format=os.getenv("CHAT_FORMAT", "").strip() or None,
            n_ctx=_env_int("N_CTX", 8192, minimum=256),
            n_gpu_layers=n_gpu_layers,
            temperature=_env_float("TEMPERATURE", 0.1),
            max_new_tokens=_env_int("MAX_NEW_TOKENS", 1024, minimum=1),
            tool_result_max_chars=_env_int("TOOL_RESULT_MAX_CHARS", 4000, minimum=100),
            turn_budget=_env_int("TURN_BUDGET", 30, minimum=1),
            session_budget=_env_int("SESSION_BUDGET", 300, minimum=1),
            max_steps_per_turn=_env_int("MAX_STEPS_PER_TURN", 8, minimum=1),
            max_writes_per_turn=_env_int("MAX_WRITES_PER_TURN", 3, minimum=0),
            llm_call_cost=_env_int("LLM_CALL_COST", 1, minimum=0),
            max_tokens_per_turn=_env_int("MAX_TOKENS_PER_TURN", 100_000, minimum=0),
            max_tokens_per_session=_env_int("MAX_TOKENS_PER_SESSION", 1_000_000, minimum=0),
            # read_tool_cost=_env_int("READ_TOOL_COST", 1, minimum=0),
            # plan_tool_cost=_env_int("PLAN_TOOL_COST", 3, minimum=0),
            # write_tool_cost=_env_int("WRITE_TOOL_COST", 5, minimum=0),
            enable_thinking=_env_bool("ENABLE_THINKING", False),
            verbose=_env_bool("VERBOSE", False),
            llm_provider=llm_provider,
            openai_env_file=openai_env_file,
        )


@dataclass(frozen=True)
class Context:
    """Trusted, immutable context injected into graph nodes and tools via LangGraph Runtime.

    Keep secrets out of Context: tools should obtain DB access through a controlled
    database/repository helper (e.g. ``get_database(runtime.context.settings)``),
    never by exposing credentials or student/account IDs as model-supplied args.
    """

    settings: Settings
    session_id: str
    policy: BudgetPolicy

    @property
    def student_id(self) -> str:
        """Convenience accessor for the authenticated student scope."""
        return self.settings.student_id

    @property
    def account_id(self) -> int | None:
        """Configured account scope; ``None`` means tools must resolve the account."""
        return self.settings.account_id