"""Minimal PostgreSQL helper used by PostgresLongTermMemory.

If you already have a studentwallet/database.py for your finance tools, keep it and
make sure it offers: init_schema(path), execute(sql, params), fetch_one, fetch_all, close().
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from studentwallet.config import Settings


class Database:
    """Connection pool; every call is one short transaction (commit on exit)."""

    def __init__(self, url: str) -> None:
        self._pool = ConnectionPool(url, min_size=1, max_size=4,
                                    kwargs={"row_factory": dict_row}, open=True)

    def init_schema(self, path: str | Path) -> None:
        with self._pool.connection() as conn:
            conn.execute(Path(path).read_text(encoding="utf-8"))

    def execute(self, sql: str, params=None) -> None:
        with self._pool.connection() as conn:
            conn.execute(sql, params)

    def fetch_one(self, sql: str, params=None):
        with self._pool.connection() as conn:
            return conn.execute(sql, params).fetchone()

    def fetch_all(self, sql: str, params=None):
        with self._pool.connection() as conn:
            return conn.execute(sql, params).fetchall()

    def close(self) -> None:
        self._pool.close()


@lru_cache(maxsize=1)
def _cached(url: str) -> Database:
    return Database(url)


def get_database(settings: Settings) -> Database:
    if not settings.database_url:
        raise ValueError("DATABASE_URL is required")
    return _cached(settings.database_url)
