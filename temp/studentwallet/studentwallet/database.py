"""Thin PostgreSQL helper (psycopg 3 + connection pool).

Used in two places:
    * memory.PostgresEventStore - logs every query / tool call / response;
    * your tool implementations - `get_database().fetch_all(...)`.

psycopg is imported lazily so the rest of the project (and the unit tests)
work without a database driver installed.

Each helper opens a connection from the pool, runs ONE statement and commits
when the `with` block ends, so a failed statement never leaves a half-done
transaction behind. If a tool needs several statements to succeed or fail
together (e.g. update a row + write the audit_log row), use `transaction()`.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence

from studentwallet.config import Settings


class Database:
    """Small wrapper around a psycopg connection pool. Rows are dicts."""

    def __init__(self, dsn: str, min_size: int = 1, max_size: int = 4):
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        self._pool = ConnectionPool(
            dsn,
            min_size=min_size,
            max_size=max_size,
            kwargs={"row_factory": dict_row},
            open=True,
        )

    # ------------------------------------------------------------- single SQL
    def execute(self, sql: str, params: Optional[Sequence[Any]] = None) -> None:
        """Run a statement that returns nothing (INSERT/UPDATE/DDL)."""
        with self._pool.connection() as conn:
            conn.execute(sql, params)

    def fetch_all(self, sql: str, params: Optional[Sequence[Any]] = None) -> list[dict]:
        """Run a query and return all rows as a list of dicts."""
        with self._pool.connection() as conn:
            return conn.execute(sql, params).fetchall()

    def fetch_one(self, sql: str, params: Optional[Sequence[Any]] = None) -> Optional[dict]:
        """Run a query and return the first row (or None).

        Also works for `INSERT ... RETURNING id`.
        """
        with self._pool.connection() as conn:
            return conn.execute(sql, params).fetchone()

    # ----------------------------------------------------------- multi-step SQL
    @contextmanager
    def transaction(self) -> Iterator[Any]:
        """Yield a connection; everything inside commits or rolls back together.

            with db.transaction() as conn:
                conn.execute("UPDATE ...", (...))
                conn.execute("INSERT INTO audit_log ...", (...))
        """
        with self._pool.connection() as conn:
            yield conn

    # ------------------------------------------------------------------ admin
    def init_schema(self, schema_path: Path) -> None:
        """Create all tables by running db/schema.sql (safe to re-run)."""
        self.execute(schema_path.read_text(encoding="utf-8"))

    def close(self) -> None:
        self._pool.close()


_database: Optional[Database] = None


def get_database(settings: Optional[Settings] = None) -> Database:
    """Return the process-wide Database, creating it on first use."""
    global _database
    if _database is None:
        _database = Database((settings or Settings.from_env()).database_url)
    return _database
