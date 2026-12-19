"""Shared helpers for StudentWallet agent tools."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langgraph.prebuilt import ToolRuntime

from StudentWallet.common.config import Context
from StudentWallet.expansions.bank_simulation import SimulatedBank
from StudentWallet.expansions.postgresql_database import get_database

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def bank_from_runtime(runtime: ToolRuntime[Context]) -> SimulatedBank:
    """Resolve the shared PostgreSQL pool from trusted runtime context."""
    db = get_database(runtime.context.settings)
    return SimulatedBank(db)


def resolve_timezone(timezone: Optional[str], runtime: ToolRuntime[Context]) -> str:
    """Return explicit timezone or fall back to trusted Settings.timezone."""
    tz_name = (timezone or runtime.context.settings.timezone or "Europe/Berlin").strip()
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unrecognized IANA timezone: {tz_name!r}") from exc
    return tz_name


def attach_monetary_metadata(
    payload: dict[str, Any],
    *,
    runtime: ToolRuntime[Context],
    timezone: str,
    period: Optional[dict[str, Optional[str]]] = None,
) -> dict[str, Any]:
    """Guarantee currency, exact period, timezone, and ISO 8601 source_timestamp."""
    enriched = dict(payload)
    enriched.setdefault("currency", runtime.context.settings.default_currency)
    enriched["timezone"] = timezone
    enriched["source_timestamp"] = datetime.now(ZoneInfo(timezone)).isoformat()
    if period is not None:
        enriched["period"] = period
    return enriched


def validate_iso_date(value: Optional[str], field_name: str) -> Optional[str]:
    if value is None:
        return None
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError as exc:
        raise ValueError(f"{field_name} must be YYYY-MM-DD, got {value!r}.") from exc


def validate_period(period: Optional[str]) -> Optional[str]:
    if period is None:
        return None
    clean = period.strip()
    if not _PERIOD_RE.fullmatch(clean):
        raise ValueError(f"period must be YYYY-MM, got {period!r}.")
    return clean


def validate_currency(currency: Optional[str], runtime: ToolRuntime[Context]) -> str:
    clean = (currency or runtime.context.settings.default_currency).strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", clean):
        raise ValueError(f"Invalid ISO-4217 currency code: {currency!r}.")
    return clean