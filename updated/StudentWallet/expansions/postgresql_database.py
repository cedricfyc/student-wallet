"""Minimal PostgreSQL connection-pool helper used by long-term memory and tools."""

from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from StudentWallet.common.config import Settings


class PostgresqlDatabase:
    """Thin wrapper over ``psycopg_pool.ConnectionPool``.

    Each helper method executes inside one short transaction (committed on exit).
    """

    def __init__(self, url: str, *, min_size: int = 1, max_size: int = 4) -> None:
        self._url = url
        self._closed = False
        self._pool = ConnectionPool(
            url,
            min_size=min_size,
            max_size=max_size,
            kwargs={"row_factory": dict_row},
            open=True,
        )

    @property
    def is_closed(self) -> bool:
        """Return ``True`` once the underlying pool has been closed."""
        return self._closed

    def init_schema(self, path: str | Path) -> None:
        """Apply an idempotent SQL schema file (e.g. ``StudentWallet/db/schema.sql``)."""
        schema_path = Path(path)
        if not schema_path.is_file():
            raise FileNotFoundError(f"Database schema file not found: {schema_path}")
        sql = schema_path.read_text(encoding="utf-8")
        with self._pool.connection() as conn:
            with conn.transaction():
                conn.execute(sql)

    @contextmanager
    def transaction(self) -> Generator[Any, None, None]:
        """Yield a pooled connection wrapped in an explicit transaction."""
        with self._pool.connection() as conn:
            with conn.transaction():
                yield conn

    def execute(self, sql: str, params=None) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                conn.execute(sql, params)

    def fetch_one(self, sql: str, params=None) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            with conn.transaction():
                return conn.execute(sql, params).fetchone()

    def fetch_all(self, sql: str, params=None) -> list[dict[str, Any]]:
        with self._pool.connection() as conn:
            with conn.transaction():
                return conn.execute(sql, params).fetchall()

    def close(self) -> None:
        """Close the pool and evict this instance from the module cache."""
        if not self._closed:
            self._pool.close()
            self._closed = True
            _cached.cache_clear()


@lru_cache(maxsize=1)
def _cached(url: str) -> PostgresqlDatabase:
    return PostgresqlDatabase(url)


def get_database(settings: Settings) -> PostgresqlDatabase:
    """Return a shared ``PostgresqlDatabase`` pool for ``settings.database_url``."""
    if not settings.database_url:
        raise ValueError("DATABASE_URL is required")
    db = _cached(settings.database_url)
    if db.is_closed:
        _cached.cache_clear()
        db = _cached(settings.database_url)
    return db