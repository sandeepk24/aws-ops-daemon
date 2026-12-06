"""Backward-compatible SQLite schema versioning for additive migrations.

Existing databases keep working: ``ensure_schema`` applies only missing
versions. Collectors continue to use ``CREATE TABLE IF NOT EXISTS`` for base
tables; this module tracks additive tables/indexes.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence


Migration = tuple[int, str, Callable[[sqlite3.Connection], None]]


def ensure_schema(
    connection: sqlite3.Connection,
    *,
    namespace: str,
    migrations: Sequence[Migration],
) -> int:
    """Apply pending migrations for ``namespace``. Returns current version."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            namespace TEXT NOT NULL,
            version INTEGER NOT NULL,
            applied_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (namespace, version)
        )
        """
    )
    row = connection.execute(
        "SELECT COALESCE(MAX(version), 0) FROM schema_migrations WHERE namespace = ?",
        (namespace,),
    ).fetchone()
    current = int(row[0] if row else 0)
    for version, _label, apply in sorted(migrations, key=lambda m: m[0]):
        if version <= current:
            continue
        apply(connection)
        connection.execute(
            "INSERT INTO schema_migrations(namespace, version) VALUES (?, ?)",
            (namespace, version),
        )
        current = version
    connection.commit()
    return current
