"""Helpers shared by all tools.

CONVENTIONS EVERY TOOL SHOULD FOLLOW
------------------------------------
* Dates are ISO 8601 strings: "2026-12-07" (date) or
  "2026-12-07T13:49:00+01:00" (timestamp). Periods are "YYYY-MM".
* The timezone is explicit and defaults to Europe/Berlin.
* Every tool that returns money must include the currency, the exact period
  it covers and the timestamp at which the data was read. Use
  `build_money_result()` below so the shape is always identical.
* Never raise for "no data": return an empty list / zero totals.
* Raise `ValueError` with a clear message for invalid input; the agent sends
  the message back to the model so it can retry.
* Write tools must be idempotent-safe and write an `audit_log` row.

To talk to PostgreSQL inside a tool:

    from studentwallet.database import get_database
    rows = get_database().fetch_all("SELECT ... WHERE account_id = %s", (account_id,))
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

DEFAULT_TIMEZONE = "Europe/Berlin"


def now_iso(timezone: str = DEFAULT_TIMEZONE) -> str:
    """Current time as an ISO 8601 string with an explicit UTC offset."""
    return datetime.now(ZoneInfo(timezone)).isoformat(timespec="seconds")


def build_money_result(
    data: Any,
    *,
    currency: str,
    period_start: str,
    period_end: str,
    timezone: str = DEFAULT_TIMEZONE,
) -> dict[str, Any]:
    """Wrap `data` in the standard envelope required for monetary results.

    Returns:
        {
          "currency": "EUR",
          "period": {"start": "...", "end": "...", "timezone": "Europe/Berlin"},
          "source_timestamp": "2026-12-07T13:49:00+01:00",
          "data": <whatever the tool computed>
        }
    """
    return {
        "currency": currency,
        "period": {"start": period_start, "end": period_end, "timezone": timezone},
        "source_timestamp": now_iso(timezone),
        "data": data,
    }
