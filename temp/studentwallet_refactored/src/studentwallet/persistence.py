"""PostgreSQL-backed LangGraph persistence with explicit pool lifecycle.

PostgresSaver stores graph checkpoints (thread state/message history).
PostgresStore stores cross-thread application memory (currently student facts).

These are LangGraph infrastructure tables, not the future finance ledger.
The PostgreSQL database and role must exist before this module connects.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from studentwallet.config import Settings


@dataclass
class PostgresPersistence:
    """Owns the shared connection pool and LangGraph persistence adapters."""

    pool: Any
    checkpointer: Any
    store: Any

    def close(self) -> None:
        """Close pool cleanly during application shutdown."""
        self.pool.close()


def postgres_persistence(settings: Settings) -> PostgresPersistence:
    """Create and initialize PostgresSaver and PostgresStore.

    setup() is idempotent for the supported LangGraph Postgres packages.
    It creates LangGraph's own tables; it does not provision the database,
    create finance tables, or run application-specific migrations.
    """
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.store.postgres import PostgresStore
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        conninfo=settings.database_url,
        min_size=1,
        max_size=8,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    )
    try:
        pool.open(wait=True)
        checkpointer = PostgresSaver(pool)
        store = PostgresStore(pool)
        checkpointer.setup()
        store.setup()
        return PostgresPersistence(pool, checkpointer, store)
    except Exception:
        pool.close()
        raise
