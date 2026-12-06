"""SQLite connection helpers for integrity and bounded concurrency.

This platform uses SQLite (not DuckDB). WAL + busy_timeout reduce writer stalls
when the API serves reads during collect/publish cycles under the ops single-writer lock.

Prefer short transactions via ``write_transaction`` and batch writes with a single
commit. Writer concurrency is controlled by the ops single-writer lock plus
``busy_timeout``; do not open long-lived write transactions during collection.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


def connect_sqlite(database_path: Path | str, *, timeout: float = 30.0) -> sqlite3.Connection:
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=timeout)
    connection.execute("PRAGMA journal_mode=WAL;")
    connection.execute("PRAGMA busy_timeout=30000;")
    connection.execute("PRAGMA foreign_keys=ON;")
    connection.execute("PRAGMA synchronous=NORMAL;")
    # Encourage batched page writes under WAL without sacrificing durability much.
    connection.execute("PRAGMA wal_autocheckpoint=1000;")
    return connection


@contextmanager
def write_transaction(
    database_path: Path | str,
    *,
    timeout: float = 30.0,
) -> Iterator[sqlite3.Connection]:
    """Open a short write transaction and commit on success.

    Callers should keep work inside the ``with`` block minimal (batch inserts,
    then exit) so readers are not blocked longer than necessary.
    """
    connection = connect_sqlite(database_path, timeout=timeout)
    try:
        connection.execute("BEGIN IMMEDIATE;")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def executemany_batched(
    connection: sqlite3.Connection,
    sql: str,
    rows: list[tuple],
    *,
    batch_size: int = 500,
) -> int:
    """Execute many rows in batches inside the caller's open transaction."""
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")
    written = 0
    for start in range(0, len(rows), batch_size):
        chunk = rows[start : start + batch_size]
        connection.executemany(sql, chunk)
        written += len(chunk)
    return written
