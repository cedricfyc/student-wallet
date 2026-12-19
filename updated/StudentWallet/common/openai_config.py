"""Isolated configuration loader for optional OpenAI API backend."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from dotenv import dotenv_values

VALID_REASONING_EFFORTS: frozenset[str] = frozenset(
    {"none", "low", "medium", "high"}
)


def _parse_int(
    values: Mapping[str, str | None],
    key: str,
    default: int,
    *,
    minimum: int = 1,
) -> int:
    raw = (values.get(key) or "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError as exc:
        raise ValueError(f"{key} must be an integer; received {raw!r}") from exc
    if parsed < minimum:
        raise ValueError(f"{key} must be >= {minimum}")
    return parsed


def _parse_float(
    values: Mapping[str, str | None],
    key: str,
    default: float,
    *,
    minimum: float = 0.0,
    maximum: float = 2.0,
) -> float:
    raw = (values.get(key) or "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
    except ValueError as exc:
        raise ValueError(f"{key} must be a number; received {raw!r}") from exc
    if not (minimum <= parsed <= maximum):
        raise ValueError(f"{key} must be between {minimum} and {maximum}")
    return parsed


def _parse_optional_bool(
    values: Mapping[str, str | None],
    key: str,
) -> bool | None:
    raw = (values.get(key) or "").strip().lower()
    if not raw:
        return None
    if raw in ("true", "1", "yes"):
        return True
    if raw in ("false", "0", "no"):
        return False
    raise ValueError(f"{key} must be True or False; received {raw!r}")


@dataclass(frozen=True)
class OpenAISettings:
    """Validated settings read exclusively from ``openai_api.env``."""

    api_key: str
    model: str = "gpt-6-luna"
    reasoning_effort: str = "none"
    temperature: float | None = 0.1
    max_tokens: int = 1024
    max_context_tokens: int = 128_000
    timeout: float = 60.0
    max_retries: int = 2
    base_url: str | None = None
    use_responses_api: bool | None = True

    @classmethod
    def from_env_file(cls, env_path: str | Path = "openai_api.env") -> "OpenAISettings":
        path = Path(env_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(
                f"OpenAI env file not found: {path}. Create it or update OPENAI_ENV_FILE."
            )

        values = dotenv_values(path)

        api_key = (values.get("OPENAI_API_KEY") or "").strip()
        if not api_key:
            raise ValueError(f"OPENAI_API_KEY is required in {path}")

        model = (values.get("OPENAI_MODEL") or "gpt-6-luna").strip()
        if not model:
            raise ValueError(f"OPENAI_MODEL cannot be empty in {path}")

        reasoning_effort = (
            (values.get("OPENAI_REASONING_EFFORT") or "none").strip().lower()
        )
        if reasoning_effort not in VALID_REASONING_EFFORTS:
            allowed = ", ".join(sorted(VALID_REASONING_EFFORTS))
            raise ValueError(
                f"OPENAI_REASONING_EFFORT must be one of ({allowed}); received {reasoning_effort!r}"
            )

        # OpenAI allows sampling temperature only when reasoning_effort == "none".
        temperature: float | None = None
        if reasoning_effort == "none":
            temperature = _parse_float(
                values, "OPENAI_TEMPERATURE", 0.1, minimum=0.0, maximum=2.0
            )
        else:
            # No temperature setting if not on reasoning=None, else error from API
            temperature = None

        return cls(
            api_key=api_key,
            model=model,
            reasoning_effort=reasoning_effort,
            temperature=temperature,
            max_tokens=_parse_int(values, "OPENAI_MAX_TOKENS", 1024, minimum=1),
            max_context_tokens=_parse_int(
                values, "OPENAI_MAX_CONTEXT_TOKENS", 128_000, minimum=1024
            ),
            timeout=_parse_float(
                values, "OPENAI_TIMEOUT", 60.0, minimum=1.0, maximum=600.0
            ),
            max_retries=_parse_int(values, "OPENAI_MAX_RETRIES", 2, minimum=0),
            base_url=(values.get("OPENAI_BASE_URL") or "").strip() or None,
            use_responses_api=_parse_optional_bool(values, "OPENAI_USE_RESPONSES_API"),
        )