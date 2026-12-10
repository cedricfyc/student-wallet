"""PostgreSQL facade for the simulated student bank.

Uses ``PostgresqlDatabase`` from ``StudentWallet.expansions.postgresql_database``
and enforces student ownership on every query so a tool call can never read or
modify another student's account.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from StudentWallet.expansions.postgresql_database import PostgresqlDatabase

BANK_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "bank_schema.sql"


class SimulatedBank:
    """Minimal transactional bank repository backed by PostgreSQL."""

    def __init__(self, db: PostgresqlDatabase) -> None:
        self._db = db

    # ------------------------------------------------------------------ setup
    def init_schema(self, path: str | Path = BANK_SCHEMA_PATH) -> None:
        """Create the simulated bank tables idempotently."""
        self._db.init_schema(path)

    def seed_demo_data(self, student_id: str, currency: str = "EUR") -> int:
        """Insert a starter student account with sample income, expenses, and bills.

        Idempotent: if ``student_id`` already has an account, returns its ID unchanged.
        """
        existing = self._db.fetch_one(
            "SELECT id FROM bank_accounts WHERE student_id = %s ORDER BY id ASC LIMIT 1",
            (student_id,),
        )
        if existing:
            return int(existing["id"])

        today = date.today()
        with self._db.transaction() as conn:
            acct = conn.execute(
                "INSERT INTO bank_accounts (student_id, account_name, currency, balance) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                (student_id, "Student Checking", currency.upper(), 645.50),
            ).fetchone()
            account_id = int(acct["id"])

            # Sample income entries
            conn.execute(
                "INSERT INTO bank_transactions (account_id, tx_type, amount, category, description, occurred_on) "
                "VALUES "
                "(%s, 'income', 550.00, 'stipend', 'Monthly student stipend', %s), "
                "(%s, 'income', 320.00, 'part_time', 'Campus library shift payout', %s), "
                "(%s, 'expense', 24.50, 'food', 'Weekly groceries', %s), "
                "(%s, 'expense', 12.00, 'books', 'Used calculus workbook', %s)",
                (
                    account_id, today - timedelta(days=9),
                    account_id, today - timedelta(days=4),
                    account_id, today - timedelta(days=2),
                    account_id, today - timedelta(days=1),
                ),
            )

            # Sample recurring expenses
            conn.execute(
                "INSERT INTO bank_recurring_expenses (account_id, name, amount, category, billing_day, frequency) "
                "VALUES "
                "(%s, 'Dorm Rent', 380.00, 'housing', 1, 'monthly'), "
                "(%s, 'Semester Transit Pass', 29.00, 'transport', 5, 'monthly'), "
                "(%s, 'Music Streaming', 5.99, 'subscriptions', 15, 'monthly')",
                (account_id, account_id, account_id),
            )
            return account_id

    # ------------------------------------------------------------ internals
    def _resolve_account(self, student_id: str, account_id: Optional[int]) -> dict[str, Any]:
        """Fetch and verify the student's account row."""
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

    # ------------------------------------------------------------------ reads
    def get_account_balance(
        self, student_id: str, account_id: Optional[int] = None
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        return {
            "account_id": int(acct["id"]),
            "account_name": acct["account_name"],
            "balance": round(float(acct["balance"]), 2),
            "currency": acct["currency"].strip(),
        }

    def get_income(
        self,
        student_id: str,
        account_id: Optional[int] = None,
        *,
        days: int = 30,
        limit: int = 20,
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        since = date.today() - timedelta(days=max(1, days))
        rows = self._db.fetch_all(
            "SELECT id, amount, category, description, occurred_on "
            "FROM bank_transactions "
            "WHERE account_id = %s AND tx_type = 'income' AND occurred_on >= %s "
            "ORDER BY occurred_on DESC, id DESC LIMIT %s",
            (acct["id"], since, max(1, limit)),
        )
        entries = [
            {
                "id": int(r["id"]),
                "amount": round(float(r["amount"]), 2),
                "category": r["category"],
                "description": r["description"],
                "date": r["occurred_on"].isoformat(),
            }
            for r in rows
        ]
        return {
            "account_id": int(acct["id"]),
            "currency": acct["currency"].strip(),
            "days": days,
            "total_income": round(sum(e["amount"] for e in entries), 2),
            "entries": entries,
        }

    def get_recurring_expenses(
        self, student_id: str, account_id: Optional[int] = None
    ) -> dict[str, Any]:
        acct = self._resolve_account(student_id, account_id)
        rows = self._db.fetch_all(
            "SELECT id, name, amount, category, billing_day, frequency "
            "FROM bank_recurring_expenses "
            "WHERE account_id = %s AND active = TRUE "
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
            }
            for r in rows
        ]
        monthly_total = sum(
            i["amount"] for i in items if i["frequency"] == "monthly"
        )
        return {
            "account_id": int(acct["id"]),
            "currency": acct["currency"].strip(),
            "monthly_total": round(monthly_total, 2),
            "recurring_expenses": items,
        }

    # ----------------------------------------------------------------- writes
    def add_expense(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        amount: float,
        category: str,
        description: str = "",
        occurred_on: Optional[str] = None,
    ) -> dict[str, Any]:
        if amount <= 0:
            raise ValueError("Expense amount must be greater than 0.")
        tx_date = date.fromisoformat(occurred_on) if occurred_on else date.today()
        acct = self._resolve_account(student_id, account_id)

        # Atomic transaction: insert expense row + deduct from account balance.
        with self._db.transaction() as conn:
            tx = conn.execute(
                "INSERT INTO bank_transactions "
                "(account_id, tx_type, amount, category, description, occurred_on) "
                "VALUES (%s, 'expense', %s, %s, %s, %s) "
                "RETURNING id, amount, category, description, occurred_on",
                (acct["id"], round(float(amount), 2), category.strip().lower(), description.strip(), tx_date),
            ).fetchone()

            updated = conn.execute(
                "UPDATE bank_accounts SET balance = balance - %s WHERE id = %s RETURNING balance",
                (round(float(amount), 2), acct["id"]),
            ).fetchone()

        return {
            "status": "recorded",
            "transaction": {
                "id": int(tx["id"]),
                "amount": round(float(tx["amount"]), 2),
                "category": tx["category"],
                "description": tx["description"],
                "date": tx["occurred_on"].isoformat(),
            },
            "new_balance": round(float(updated["balance"]), 2),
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
        row = self._db.fetch_one(
            "INSERT INTO bank_recurring_expenses "
            "(account_id, name, amount, category, billing_day, frequency) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "RETURNING id, name, amount, category, billing_day, frequency",
            (acct["id"], name.strip(), round(float(amount), 2), category.strip().lower(), billing_day, freq),
        )
        return {
            "status": "created",
            "recurring_expense": {
                "id": int(row["id"]),
                "name": row["name"],
                "amount": round(float(row["amount"]), 2),
                "category": row["category"],
                "billing_day": int(row["billing_day"]),
                "frequency": row["frequency"],
            },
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
        if recurring_id is not None:
            row = self._db.fetch_one(
                "UPDATE bank_recurring_expenses SET active = FALSE "
                "WHERE id = %s AND account_id = %s AND active = TRUE "
                "RETURNING id, name, amount, category",
                (recurring_id, acct["id"]),
            )
        else:
            row = self._db.fetch_one(
                "UPDATE bank_recurring_expenses SET active = FALSE "
                "WHERE account_id = %s AND active = TRUE AND LOWER(name) = LOWER(%s) "
                "RETURNING id, name, amount, category",
                (acct["id"], name.strip()),
            )

        if row is None:
            return {
                "status": "not_found",
                "message": "No active recurring expense matched the provided ID or name.",
            }
        return {
            "status": "removed",
            "removed": {
                "id": int(row["id"]),
                "name": row["name"],
                "amount": round(float(row["amount"]), 2),
                "category": row["category"],
            },
            "currency": acct["currency"].strip(),
        }