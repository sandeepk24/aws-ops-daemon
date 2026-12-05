"""SQLite connection helpers for integrity and bounded concurrency.

This platform uses SQLite (not DuckDB). WAL + busy_timeout reduce writer stalls
when the API serves reads during collect/publish cycles under the ops single-writer lock.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path


def connect_sqlite(database_path: Path | str, *, timeout: float = 30.0) -> sqlite3.Connection:
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=timeout)
    connection.execute("PRAGMA journal_mode=WAL;")
    connection.execute("PRAGMA busy_timeout=30000;")
    connection.execute("PRAGMA foreign_keys=ON;")
    connection.execute("PRAGMA synchronous=NORMAL;")
    return connection
