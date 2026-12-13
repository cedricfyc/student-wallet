"""PostgreSQL facade for the simulated student bank and wallet ledger.

Enforces student ownership on every query so a tool call cannot read or
modify another student's account.
"""

from __future__ import annotations

import calendar
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from StudentWallet.expansions.postgresql_database import PostgresqlDatabase

BANK_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "bank_schema.sql"


def _month_bounds(period: str) -> tuple[date, date]:
    year_s, month_s = period.split("-")
    year, month = int(year_s), int(month_s)
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def _prev_period(period: str) -> str:
    year_s, month_s = period.split("-")
    year, month = int(year_s), int(month_s)
    if month == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{month - 1:02d}"


def _today_in_tz(timezone_name: str) -> date:
    return datetime.now(ZoneInfo(timezone_name)).date()


def _serialize_tx(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "tx_type": row["tx_type"],
        "amount": round(float(row["amount"]), 2),
        "currency": row["currency"].strip(),
        "category": row["category"],
        "merchant": row["merchant"],
        "description": row["description"],
        "date": row["occurred_on"].isoformat(),
        "record_source": row["record_source"],
        "reviewed": bool(row["reviewed"]),
        "reviewed_at": row["reviewed_at"].isoformat() if row["reviewed_at"] else None,
        "voided": row["deleted_at"] is not None,
    }


class SimulatedBank:
    """Transactional bank and manual-expense repository backed by PostgreSQL."""

    def __init__(self, db: PostgresqlDatabase) -> None:
        self._db = db

    # ------------------------------------------------------------------ setup
    def init_schema(self, path: str | Path = BANK_SCHEMA_PATH) -> None:
        """Create/migrate bank tables idempotently."""
        self._db.init_schema(path)

    def seed_demo_data(self, student_id: str, currency: str = "EUR") -> int:
        """Insert a starter student account if none exists."""
        existing = self._db.fetch_one(
            "SELECT id FROM bank_accounts WHERE student_id = %s ORDER BY id ASC LIMIT 1",
            (student_id,),
        )
        if existing:
            return int(existing["id"])

        with self._db.transaction() as conn:
            acct = conn.execute(
                "INSERT INTO bank_accounts (student_id, account_name, currency, balance) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                (student_id, "Student Checking", currency.upper(), 645.50),
            ).fetchone()
            return int(acct["id"])

    # ------------------------------------------------------------ internals
    def _resolve_account(
        self, student_id: str, account_id: Optional[int]
    ) -> dict[str, Any]:
        if account_id is not None:
            row = self._db.fetch_one(
                "SELECT id, student_id, account_name, currency, balance "
                "FROM bank_accounts WHERE id = %s AND student_id = %s",
                (account_id, student_id),
            )
        else:
            row = self._db.fetch_one(
                "SELECT id, student_id, account_name, currency, balance "
                "FROM bank_accounts WHERE student_id = %s ORDER BY id ASC LIMIT 1",
                (student_id,),
            )

        if row is None:
            raise ValueError(
                f"No bank account found for student_id={student_id!r}"
                + (f" and account_id={account_id}" if account_id is not None else "")
            )
        return row

    def _audit(
        self,
        conn: Any,
        *,
        account_id: int,
        entity_type: str,
        entity_id: int,
        action: str,
        old_values: Optional[dict[str, Any]] = None,
        new_values: Optional[dict[str, Any]] = None,
        note: str = "",
    ) -> None:
        conn.execute(
            "INSERT INTO bank_audit_events "
            "(account_id, entity_type, entity_id, action, old_values, new_values, note) "
            "VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)",
            (
                account_id,
                entity_type,
                entity_id,
                action,
                json.dumps(old_values) if old_values is not None else None,
                json.dumps(new_values) if new_values is not None else None,
                note.strip(),
            ),
        )

    def _manual_expenses_total(
        self, account_id: int, *, up_to: Optional[date] = None
    ) -> float:
        if up_to is not None:
            row = self._db.fetch_one(
                "SELECT COALESCE(SUM(amount), 0) AS total "
                "FROM bank_transactions "
                "WHERE account_id = %s AND tx_type = 'expense' "
                "  AND record_source = 'manual' AND deleted_at IS NULL "
                "  AND occurred_on <= %s",
                (account_id, up_to),
            )
        else:
            row = self._db.fetch_one(
                "SELECT COALESCE(SUM(amount), 0) AS total "
                "FROM bank_transactions "
                "WHERE account_id = %s AND tx_type = 'expense' "
                "  AND record_source = 'manual' AND deleted_at IS NULL",
                (account_id,),
            )
        return round(float(row["total"]), 2) if row else 0.0

    # ------------------------------------------------------------------ reads
    def get_account_balance(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        as_of: Optional[str] = None,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        acct_id = int(acct["id"])
        ledger_balance = float(acct["balance"])
        today = _today_in_tz(timezone)

        if as_of:
            as_of_date = date.fromisoformat(as_of[:10])
            # Rewind bank-ledger movements occurring after `as_of_date`.
            delta_row = self._db.fetch_one(
                "SELECT "
                "  COALESCE(SUM(CASE WHEN tx_type = 'income' THEN amount ELSE 0 END), 0) AS inc_after, "
                "  COALESCE(SUM(CASE WHEN tx_type = 'expense' THEN amount ELSE 0 END), 0) AS exp_after "
                "FROM bank_transactions "
                "WHERE account_id = %s AND record_source = 'bank' "
                "  AND deleted_at IS NULL AND occurred_on > %s",
                (acct_id, as_of_date),
            )
            inc_after = float(delta_row["inc_after"]) if delta_row else 0.0
            exp_after = float(delta_row["exp_after"]) if delta_row else 0.0
            current_balance = round(ledger_balance - inc_after + exp_after, 2)
            manual_pending = self._manual_expenses_total(acct_id, up_to=as_of_date)
            effective_as_of = as_of
        else:
            current_balance = round(ledger_balance, 2)
            manual_pending = self._manual_expenses_total(acct_id)
            effective_as_of = datetime.now(ZoneInfo(timezone)).isoformat()

        available_balance = round(current_balance - manual_pending, 2)
        return {
            "account_id": acct_id,
            "account_name": acct["account_name"],
            "current_balance": current_balance,
            "available_balance": available_balance,
            "unsettled_manual_expenses": manual_pending,
            "currency": acct["currency"].strip(),
            "period": {"as_of": effective_as_of, "local_date": today.isoformat()},
        }

    def get_todays_expenses(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        today = _today_in_tz(timezone)
        return self.get_expenses(
            student_id,
            account_id,
            date_from=today.isoformat(),
            date_to=today.isoformat(),
            limit=200,
        )

    def get_weeks_expenses(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        week_start: Optional[str] = None,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        if week_start:
            start = date.fromisoformat(week_start)
        else:
            today = _today_in_tz(timezone)
            start = today - timedelta(days=today.weekday())  # Monday
        end = start + timedelta(days=6)
        return self.get_expenses(
            student_id,
            account_id,
            date_from=start.isoformat(),
            date_to=end.isoformat(),
            limit=500,
        )

    def get_expenses(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        category: Optional[str] = None,
        merchant: Optional[str] = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        clauses = [
            "account_id = %s",
            "tx_type = 'expense'",
            "deleted_at IS NULL",
        ]
        params: list[Any] = [acct["id"]]

        if date_from:
            clauses.append("occurred_on >= %s")
            params.append(date.fromisoformat(date_from))
        if date_to:
            clauses.append("occurred_on <= %s")
            params.append(date.fromisoformat(date_to))
        if category:
            clauses.append("LOWER(category) = LOWER(%s)")
            params.append(category.strip())
        if merchant:
            clauses.append("(merchant ILIKE %s OR description ILIKE %s)")
            like = f"%{merchant.strip()}%"
            params.extend([like, like])

        params.append(max(1, min(limit, 500)))
        sql = (
            "SELECT id, tx_type, amount, currency, category, merchant, description, "
            "       occurred_on, record_source, reviewed, reviewed_at, deleted_at "
            f"FROM bank_transactions WHERE {' AND '.join(clauses)} "
            "ORDER BY occurred_on DESC, id DESC LIMIT %s"
        )
        rows = self._db.fetch_all(sql, tuple(params))
        entries = [_serialize_tx(r) for r in rows]
        return {
            "account_id": int(acct["id"]),
            "currency": acct["currency"].strip(),
            "period": {"from": date_from, "to": date_to},
            "count": len(entries),
            "total_expenses": round(sum(e["amount"] for e in entries), 2),
            "entries": entries,
        }

    def get_income(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        include_expected: bool = True,
        limit: int = 20,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        today = _today_in_tz(timezone)
        start = date.fromisoformat(date_from) if date_from else today - timedelta(days=30)
        end = date.fromisoformat(date_to) if date_to else today

        rows = self._db.fetch_all(
            "SELECT id, tx_type, amount, currency, category, merchant, description, "
            "       occurred_on, record_source, reviewed, reviewed_at, deleted_at "
            "FROM bank_transactions "
            "WHERE account_id = %s AND tx_type = 'income' AND deleted_at IS NULL "
            "  AND occurred_on BETWEEN %s AND %s "
            "ORDER BY occurred_on DESC, id DESC LIMIT %s",
            (acct["id"], start, end, max(1, min(limit, 200))),
        )
        entries = [_serialize_tx(r) for r in rows]

        expected_entries: list[dict[str, Any]] = []
        if include_expected:
            exp_rows = self._db.fetch_all(
                "SELECT id, name, amount, currency, category, expected_day, frequency, expected_on "
                "FROM bank_expected_income "
                "WHERE account_id = %s AND active = TRUE "
                "ORDER BY expected_day ASC, id ASC",
                (acct["id"],),
            )
            for r in exp_rows:
                expected_entries.append(
                    {
                        "id": int(r["id"]),
                        "name": r["name"],
                        "amount": round(float(r["amount"]), 2),
                        "currency": r["currency"].strip(),
                        "category": r["category"],
                        "expected_day": int(r["expected_day"]),
                        "frequency": r["frequency"],
                        "expected_on": r["expected_on"].isoformat() if r["expected_on"] else None,
                    }
                )

        return {
            "account_id": int(acct["id"]),
            "currency": acct["currency"].strip(),
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "total_income": round(sum(e["amount"] for e in entries), 2),
            "entries": entries,
            "expected_deposits": expected_entries,
            "expected_monthly_total": round(
                sum(e["amount"] for e in expected_entries if e["frequency"] == "monthly"),
                2,
            ),
        }

    def get_recurring_expenses(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        status: str = "active",
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        norm_status = (status or "active").strip().lower()
        if norm_status not in ("active", "inactive", "all"):
            raise ValueError("status must be 'active', 'inactive', or 'all'.")

        where = "account_id = %s"
        if norm_status == "active":
            where += " AND active = TRUE"
        elif norm_status == "inactive":
            where += " AND active = FALSE"

        rows = self._db.fetch_all(
            "SELECT id, name, amount, category, billing_day, frequency, active "
            f"FROM bank_recurring_expenses WHERE {where} "
            "ORDER BY billing_day ASC, id ASC",
            (acct["id"],),
        )
        items = [
            {
                "id": int(r["id"]),
                "name": r["name"],
                "amount": round(float(r["amount"]), 2),
                "category": r["category"],
                "billing_day": int(r["billing_day"]),
                "frequency": r["frequency"],
                "active": bool(r["active"]),
            }
            for r in rows
        ]
        monthly_equivalent = 0.0
        for item in items:
            if not item["active"]:
                continue
            if item["frequency"] == "monthly":
                monthly_equivalent += item["amount"]
            elif item["frequency"] == "weekly":
                monthly_equivalent += item["amount"] * 52.0 / 12.0
            elif item["frequency"] == "yearly":
                monthly_equivalent += item["amount"] / 12.0

        return {
            "account_id": int(acct["id"]),
            "currency": acct["currency"].strip(),
            "status_filter": norm_status,
            "monthly_total": round(monthly_equivalent, 2),
            "recurring_expenses": items,
        }

    def get_budget_status(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        period: Optional[str] = None,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        target_period = period or _today_in_tz(timezone).strftime("%Y-%m")
        start, end = _month_bounds(target_period)

        budget_rows = self._db.fetch_all(
            "SELECT category, amount, currency FROM bank_budgets "
            "WHERE account_id = %s AND period = %s ORDER BY category ASC",
            (acct["id"], target_period),
        )
        actual_rows = self._db.fetch_all(
            "SELECT category, COALESCE(SUM(amount), 0) AS spent "
            "FROM bank_transactions "
            "WHERE account_id = %s AND tx_type = 'expense' AND deleted_at IS NULL "
            "  AND occurred_on BETWEEN %s AND %s "
            "GROUP BY category",
            (acct["id"], start, end),
        )
        actual_map = {r["category"]: round(float(r["spent"]), 2) for r in actual_rows}
        budget_map = {r["category"]: round(float(r["amount"]), 2) for r in budget_rows}

        categories = sorted(set(budget_map) | set(actual_map))
        breakdown = []
        for cat in categories:
            budgeted = budget_map.get(cat, 0.0)
            spent = actual_map.get(cat, 0.0)
            remaining = round(budgeted - spent, 2) if budgeted > 0 else None
            pct_used = round((spent / budgeted) * 100.0, 1) if budgeted > 0 else None
            breakdown.append(
                {
                    "category": cat,
                    "budgeted": budgeted,
                    "actual": spent,
                    "remaining": remaining,
                    "percent_used": pct_used,
                    "over_budget": budgeted > 0 and spent > budgeted,
                }
            )

        total_budgeted = round(sum(budget_map.values()), 2)
        total_actual = round(sum(actual_map.values()), 2)
        return {
            "account_id": int(acct["id"]),
            "currency": acct["currency"].strip(),
            "period": {
                "month": target_period,
                "from": start.isoformat(),
                "to": end.isoformat(),
            },
            "total_budgeted": total_budgeted,
            "total_actual": total_actual,
            "total_remaining": round(total_budgeted - total_actual, 2),
            "categories": breakdown,
        }

    def get_spending_by_category(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        date_from: str,
        date_to: str,
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        start = date.fromisoformat(date_from)
        end = date.fromisoformat(date_to)
        if start > end:
            raise ValueError("date_from must be on or before date_to.")

        rows = self._db.fetch_all(
            "SELECT category, COUNT(*) AS tx_count, COALESCE(SUM(amount), 0) AS total "
            "FROM bank_transactions "
            "WHERE account_id = %s AND tx_type = 'expense' AND deleted_at IS NULL "
            "  AND occurred_on BETWEEN %s AND %s "
            "GROUP BY category ORDER BY total DESC",
            (acct["id"], start, end),
        )
        grand_total = round(sum(float(r["total"]) for r in rows), 2)
        categories = [
            {
                "category": r["category"],
                "total": round(float(r["total"]), 2),
                "tx_count": int(r["tx_count"]),
                "share_percent": round((float(r["total"]) / grand_total) * 100.0, 1)
                if grand_total > 0
                else 0.0,
            }
            for r in rows
        ]
        return {
            "account_id": int(acct["id"]),
            "currency": acct["currency"].strip(),
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "total_spending": grand_total,
            "categories": categories,
        }

    def get_transaction_details(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        transaction_id: int,
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        row = self._db.fetch_one(
            "SELECT id, tx_type, amount, currency, category, merchant, description, "
            "       occurred_on, record_source, reviewed, reviewed_at, deleted_at, void_reason, created_at "
            "FROM bank_transactions WHERE id = %s AND account_id = %s",
            (transaction_id, acct["id"]),
        )
        if row is None:
            return {
                "status": "not_found",
                "transaction_id": transaction_id,
                "currency": acct["currency"].strip(),
            }
        details = _serialize_tx(row)
        details["void_reason"] = row["void_reason"]
        details["created_at"] = row["created_at"].isoformat()
        return {
            "status": "found",
            "account_id": int(acct["id"]),
            "currency": details["currency"],
            "period": {"date": details["date"]},
            "transaction": details,
        }

    def compare_monthly_spending(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        current_period: Optional[str] = None,
        previous_period: Optional[str] = None,
        category: Optional[str] = None,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        cur_p = current_period or _today_in_tz(timezone).strftime("%Y-%m")
        prev_p = previous_period or _prev_period(cur_p)
        cur_start, cur_end = _month_bounds(cur_p)
        prev_start, prev_end = _month_bounds(prev_p)

        def _fetch_map(s: date, e: date) -> dict[str, float]:
            params: list[Any] = [acct["id"], s, e]
            cat_sql = ""
            if category:
                cat_sql = " AND LOWER(category) = LOWER(%s)"
                params.append(category)
            rows = self._db.fetch_all(
                "SELECT category, COALESCE(SUM(amount), 0) AS total "
                "FROM bank_transactions "
                "WHERE account_id = %s AND tx_type = 'expense' AND deleted_at IS NULL "
                f"  AND occurred_on BETWEEN %s AND %s{cat_sql} "
                "GROUP BY category",
                tuple(params),
            )
            return {r["category"]: round(float(r["total"]), 2) for r in rows}

        cur_map = _fetch_map(cur_start, cur_end)
        prev_map = _fetch_map(prev_start, prev_end)
        cats = sorted(set(cur_map) | set(prev_map))
        diff_rows = []
        for c in cats:
            cur_v = cur_map.get(c, 0.0)
            prev_v = prev_map.get(c, 0.0)
            delta = round(cur_v - prev_v, 2)
            pct = round((delta / prev_v) * 100.0, 1) if prev_v > 0 else None
            diff_rows.append(
                {
                    "category": c,
                    "current": cur_v,
                    "previous": prev_v,
                    "delta": delta,
                    "delta_percent": pct,
                }
            )

        cur_total = round(sum(cur_map.values()), 2)
        prev_total = round(sum(prev_map.values()), 2)
        total_delta = round(cur_total - prev_total, 2)
        return {
            "account_id": int(acct["id"]),
            "currency": acct["currency"].strip(),
            "period": {"current": cur_p, "previous": prev_p},
            "current_total": cur_total,
            "previous_total": prev_total,
            "delta": total_delta,
            "delta_percent": round((total_delta / prev_total) * 100.0, 1)
            if prev_total > 0
            else None,
            "by_category": diff_rows,
        }

    # ----------------------------------------------------------------- writes
    def add_expense(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        amount: float,
        category: str,
        currency: Optional[str] = None,
        merchant: str = "",
        description: str = "",
        occurred_on: Optional[str] = None,
    ) -> dict[str, Any]:
        if amount <= 0:
            raise ValueError("Expense amount must be greater than 0.")
        tx_date = date.fromisoformat(occurred_on) if occurred_on else date.today()
        acct = self._resolve_account(student_id, account_id)
        acct_currency = acct["currency"].strip()
        tx_currency = (currency or acct_currency).strip().upper()
        if tx_currency != acct_currency:
            raise ValueError(
                f"Currency mismatch: account uses {acct_currency}, got {tx_currency}."
            )

        # Manual expense only: never initiates a payment or modifies bank ledger balance.
        with self._db.transaction() as conn:
            tx = conn.execute(
                "INSERT INTO bank_transactions "
                "(account_id, tx_type, amount, currency, category, merchant, description, occurred_on, record_source) "
                "VALUES (%s, 'expense', %s, %s, %s, %s, %s, %s, 'manual') "
                "RETURNING id, tx_type, amount, currency, category, merchant, description, "
                "          occurred_on, record_source, reviewed, reviewed_at, deleted_at",
                (
                    acct["id"],
                    round(float(amount), 2),
                    tx_currency,
                    category.strip().lower(),
                    merchant.strip(),
                    description.strip(),
                    tx_date,
                ),
            ).fetchone()
            serialized = _serialize_tx(tx)
            self._audit(
                conn,
                account_id=int(acct["id"]),
                entity_type="transaction",
                entity_id=serialized["id"],
                action="add_manual_expense",
                new_values=serialized,
            )

        manual_total = self._manual_expenses_total(int(acct["id"]))
        available_balance = round(float(acct["balance"]) - manual_total, 2)
        return {
            "status": "recorded_manual_expense",
            "payment_initiated": False,
            "transaction": serialized,
            "current_balance": round(float(acct["balance"]), 2),
            "available_balance": available_balance,
            "currency": acct_currency,
        }

    def modify_expense(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        transaction_id: int,
        amount: Optional[float] = None,
        category: Optional[str] = None,
        merchant: Optional[str] = None,
        description: Optional[str] = None,
        occurred_on: Optional[str] = None,
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        with self._db.transaction() as conn:
            existing = conn.execute(
                "SELECT id, tx_type, amount, currency, category, merchant, description, "
                "       occurred_on, record_source, reviewed, reviewed_at, deleted_at "
                "FROM bank_transactions "
                "WHERE id = %s AND account_id = %s AND tx_type = 'expense' AND deleted_at IS NULL",
                (transaction_id, acct["id"]),
            ).fetchone()
            if existing is None:
                return {
                    "status": "not_found",
                    "message": f"No active expense found with id={transaction_id}.",
                }

            old_data = _serialize_tx(existing)
            new_amount = round(float(amount), 2) if amount is not None else float(existing["amount"])
            new_cat = category.strip().lower() if category is not None else existing["category"]
            new_merch = merchant.strip() if merchant is not None else existing["merchant"]
            new_desc = description.strip() if description is not None else existing["description"]
            new_date = date.fromisoformat(occurred_on) if occurred_on is not None else existing["occurred_on"]

            updated = conn.execute(
                "UPDATE bank_transactions "
                "SET amount = %s, category = %s, merchant = %s, description = %s, occurred_on = %s "
                "WHERE id = %s AND account_id = %s "
                "RETURNING id, tx_type, amount, currency, category, merchant, description, "
                "          occurred_on, record_source, reviewed, reviewed_at, deleted_at",
                (new_amount, new_cat, new_merch, new_desc, new_date, transaction_id, acct["id"]),
            ).fetchone()
            new_data = _serialize_tx(updated)
            self._audit(
                conn,
                account_id=int(acct["id"]),
                entity_type="transaction",
                entity_id=transaction_id,
                action="modify_expense",
                old_values=old_data,
                new_values=new_data,
            )

        return {
            "status": "modified",
            "old_transaction": old_data,
            "transaction": new_data,
            "currency": acct["currency"].strip(),
        }

    def remove_expense(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        transaction_id: int,
        reason: str = "",
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        with self._db.transaction() as conn:
            existing = conn.execute(
                "SELECT id, tx_type, amount, currency, category, merchant, description, "
                "       occurred_on, record_source, reviewed, reviewed_at, deleted_at "
                "FROM bank_transactions "
                "WHERE id = %s AND account_id = %s AND tx_type = 'expense' AND deleted_at IS NULL",
                (transaction_id, acct["id"]),
            ).fetchone()
            if existing is None:
                return {
                    "status": "not_found",
                    "message": f"No active expense found with id={transaction_id}.",
                }
            old_data = _serialize_tx(existing)
            conn.execute(
                "UPDATE bank_transactions SET deleted_at = now(), void_reason = %s "
                "WHERE id = %s AND account_id = %s",
                (reason.strip(), transaction_id, acct["id"]),
            )
            self._audit(
                conn,
                account_id=int(acct["id"]),
                entity_type="transaction",
                entity_id=transaction_id,
                action="soft_delete_expense",
                old_values=old_data,
                new_values={"voided": True, "reason": reason.strip()},
                note=reason,
            )

        return {
            "status": "voided",
            "soft_deleted": True,
            "transaction": old_data,
            "reason": reason.strip(),
            "currency": acct["currency"].strip(),
        }

    def add_recurring_expense(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        name: str,
        amount: float,
        category: str,
        billing_day: int,
        frequency: str = "monthly",
    ) -> dict[str, Any]:
        if amount <= 0:
            raise ValueError("Recurring expense amount must be greater than 0.")
        if not 1 <= billing_day <= 31:
            raise ValueError("billing_day must be between 1 and 31.")
        freq = frequency.strip().lower()
        if freq not in ("weekly", "monthly", "yearly"):
            raise ValueError("frequency must be 'weekly', 'monthly', or 'yearly'.")

        acct = self._resolve_account(student_id, account_id)
        with self._db.transaction() as conn:
            row = conn.execute(
                "INSERT INTO bank_recurring_expenses "
                "(account_id, name, amount, category, billing_day, frequency) "
                "VALUES (%s, %s, %s, %s, %s, %s) "
                "RETURNING id, name, amount, category, billing_day, frequency, active",
                (acct["id"], name.strip(), round(float(amount), 2), category.strip().lower(), billing_day, freq),
            ).fetchone()
            item = {
                "id": int(row["id"]),
                "name": row["name"],
                "amount": round(float(row["amount"]), 2),
                "category": row["category"],
                "billing_day": int(row["billing_day"]),
                "frequency": row["frequency"],
                "active": bool(row["active"]),
            }
            self._audit(
                conn,
                account_id=int(acct["id"]),
                entity_type="recurring_expense",
                entity_id=item["id"],
                action="add_recurring_expense",
                new_values=item,
            )
        return {
            "status": "created",
            "recurring_expense": item,
            "currency": acct["currency"].strip(),
        }

    def modify_recurring_expense(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        recurring_id: int,
        name: Optional[str] = None,
        amount: Optional[float] = None,
        category: Optional[str] = None,
        billing_day: Optional[int] = None,
        frequency: Optional[str] = None,
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        with self._db.transaction() as conn:
            existing = conn.execute(
                "SELECT id, name, amount, category, billing_day, frequency, active "
                "FROM bank_recurring_expenses "
                "WHERE id = %s AND account_id = %s AND active = TRUE",
                (recurring_id, acct["id"]),
            ).fetchone()
            if existing is None:
                return {
                    "status": "not_found",
                    "message": f"No active recurring expense found with id={recurring_id}.",
                }
            old_item = {
                "id": int(existing["id"]),
                "name": existing["name"],
                "amount": round(float(existing["amount"]), 2),
                "category": existing["category"],
                "billing_day": int(existing["billing_day"]),
                "frequency": existing["frequency"],
            }
            new_name = name.strip() if name is not None else existing["name"]
            new_amount = round(float(amount), 2) if amount is not None else float(existing["amount"])
            new_cat = category.strip().lower() if category is not None else existing["category"]
            new_day = billing_day if billing_day is not None else int(existing["billing_day"])
            new_freq = frequency.strip().lower() if frequency is not None else existing["frequency"]

            row = conn.execute(
                "UPDATE bank_recurring_expenses "
                "SET name = %s, amount = %s, category = %s, billing_day = %s, frequency = %s, updated_at = now() "
                "WHERE id = %s AND account_id = %s "
                "RETURNING id, name, amount, category, billing_day, frequency",
                (new_name, new_amount, new_cat, new_day, new_freq, recurring_id, acct["id"]),
            ).fetchone()
            new_item = {
                "id": int(row["id"]),
                "name": row["name"],
                "amount": round(float(row["amount"]), 2),
                "category": row["category"],
                "billing_day": int(row["billing_day"]),
                "frequency": row["frequency"],
            }
            self._audit(
                conn,
                account_id=int(acct["id"]),
                entity_type="recurring_expense",
                entity_id=recurring_id,
                action="modify_recurring_expense",
                old_values=old_item,
                new_values=new_item,
            )

        return {
            "status": "modified",
            "old_recurring_expense": old_item,
            "recurring_expense": new_item,
            "currency": acct["currency"].strip(),
        }

    def remove_recurring_expense(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        recurring_id: Optional[int] = None,
        name: Optional[str] = None,
    ) -> dict[str, Any]:
        if recurring_id is None and not (name and name.strip()):
            raise ValueError("Provide either recurring_id or name to remove a recurring expense.")

        acct = self._resolve_account(student_id, account_id)
        with self._db.transaction() as conn:
            if recurring_id is not None:
                row = conn.execute(
                    "UPDATE bank_recurring_expenses SET active = FALSE, updated_at = now() "
                    "WHERE id = %s AND account_id = %s AND active = TRUE "
                    "RETURNING id, name, amount, category",
                    (recurring_id, acct["id"]),
                ).fetchone()
            else:
                row = conn.execute(
                    "UPDATE bank_recurring_expenses SET active = FALSE, updated_at = now() "
                    "WHERE account_id = %s AND active = TRUE AND LOWER(name) = LOWER(%s) "
                    "RETURNING id, name, amount, category",
                    (acct["id"], name.strip()),
                ).fetchone()

            if row is None:
                return {
                    "status": "not_found",
                    "message": "No active recurring expense matched the provided ID or name.",
                }
            removed = {
                "id": int(row["id"]),
                "name": row["name"],
                "amount": round(float(row["amount"]), 2),
                "category": row["category"],
            }
            self._audit(
                conn,
                account_id=int(acct["id"]),
                entity_type="recurring_expense",
                entity_id=removed["id"],
                action="deactivate_recurring_expense",
                old_values=removed,
                new_values={"active": False},
            )

        return {
            "status": "removed",
            "history_preserved": True,
            "removed": removed,
            "currency": acct["currency"].strip(),
        }

    def set_budget(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        category: str,
        amount: float,
        period: Optional[str] = None,
        currency: Optional[str] = None,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        if amount <= 0:
            raise ValueError("Budget amount must be greater than 0.")
        acct = self._resolve_account(student_id, account_id)
        acct_currency = acct["currency"].strip()
        target_currency = (currency or acct_currency).strip().upper()
        target_period = period or _today_in_tz(timezone).strftime("%Y-%m")
        _month_bounds(target_period)  # validate YYYY-MM

        with self._db.transaction() as conn:
            prev = conn.execute(
                "SELECT id, amount FROM bank_budgets "
                "WHERE account_id = %s AND category = %s AND period = %s",
                (acct["id"], category, target_period),
            ).fetchone()
            row = conn.execute(
                "INSERT INTO bank_budgets (account_id, category, period, amount, currency) "
                "VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (account_id, category, period) "
                "DO UPDATE SET amount = EXCLUDED.amount, currency = EXCLUDED.currency, updated_at = now() "
                "RETURNING id, category, period, amount, currency",
                (acct["id"], category, target_period, round(float(amount), 2), target_currency),
            ).fetchone()
            new_val = {
                "id": int(row["id"]),
                "category": row["category"],
                "period": row["period"].strip(),
                "amount": round(float(row["amount"]), 2),
                "currency": row["currency"].strip(),
            }
            self._audit(
                conn,
                account_id=int(acct["id"]),
                entity_type="budget",
                entity_id=new_val["id"],
                action="set_budget",
                old_values={"amount": round(float(prev["amount"]), 2)} if prev else None,
                new_values=new_val,
            )

        return {"status": "saved", "budget": new_val, "currency": new_val["currency"]}

    def mark_transaction_reviewed(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        transaction_id: int,
        category: Optional[str] = None,
        note: str = "",
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        with self._db.transaction() as conn:
            existing = conn.execute(
                "SELECT id, tx_type, amount, currency, category, merchant, description, "
                "       occurred_on, record_source, reviewed, reviewed_at, deleted_at "
                "FROM bank_transactions "
                "WHERE id = %s AND account_id = %s AND deleted_at IS NULL",
                (transaction_id, acct["id"]),
            ).fetchone()
            if existing is None:
                return {
                    "status": "not_found",
                    "message": f"No active transaction found with id={transaction_id}.",
                }
            old_data = _serialize_tx(existing)
            new_cat = category.strip().lower() if category is not None else existing["category"]
            updated = conn.execute(
                "UPDATE bank_transactions "
                "SET reviewed = TRUE, reviewed_at = now(), category = %s "
                "WHERE id = %s AND account_id = %s "
                "RETURNING id, tx_type, amount, currency, category, merchant, description, "
                "          occurred_on, record_source, reviewed, reviewed_at, deleted_at",
                (new_cat, transaction_id, acct["id"]),
            ).fetchone()
            new_data = _serialize_tx(updated)
            self._audit(
                conn,
                account_id=int(acct["id"]),
                entity_type="transaction",
                entity_id=transaction_id,
                action="mark_reviewed",
                old_values={"category": old_data["category"], "reviewed": old_data["reviewed"]},
                new_values={"category": new_data["category"], "reviewed": True},
                note=note,
            )

        return {
            "status": "reviewed",
            "transaction": new_data,
            "currency": acct["currency"].strip(),
        }

    def create_savings_goal(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        name: str,
        target_amount: float,
        target_date: str,
        currency: Optional[str] = None,
        initial_amount: float = 0.0,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        if target_amount <= 0:
            raise ValueError("target_amount must be greater than 0.")
        if initial_amount < 0:
            raise ValueError("initial_amount cannot be negative.")
        goal_date = date.fromisoformat(target_date)
        today = _today_in_tz(timezone)
        if goal_date <= today:
            raise ValueError("target_date must be in the future.")

        acct = self._resolve_account(student_id, account_id)
        goal_currency = (currency or acct["currency"].strip()).strip().upper()
        with self._db.transaction() as conn:
            row = conn.execute(
                "INSERT INTO bank_savings_goals "
                "(account_id, name, target_amount, current_amount, currency, target_date) "
                "VALUES (%s, %s, %s, %s, %s, %s) "
                "RETURNING id, name, target_amount, current_amount, currency, target_date, status",
                (
                    acct["id"],
                    name.strip(),
                    round(float(target_amount), 2),
                    round(float(initial_amount), 2),
                    goal_currency,
                    goal_date,
                ),
            ).fetchone()
            days_left = max(1, (goal_date - today).days)
            remaining = max(0.0, float(row["target_amount"]) - float(row["current_amount"]))
            goal = {
                "id": int(row["id"]),
                "name": row["name"],
                "target_amount": round(float(row["target_amount"]), 2),
                "current_amount": round(float(row["current_amount"]), 2),
                "remaining_amount": round(remaining, 2),
                "required_daily_savings": round(remaining / days_left, 2),
                "currency": row["currency"].strip(),
                "target_date": row["target_date"].isoformat(),
                "status": row["status"],
            }
            self._audit(
                conn,
                account_id=int(acct["id"]),
                entity_type="savings_goal",
                entity_id=goal["id"],
                action="create_savings_goal",
                new_values=goal,
            )

        return {"status": "created", "savings_goal": goal, "currency": goal["currency"]}