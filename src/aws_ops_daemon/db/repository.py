"""Repository interfaces and SQLite scaffold."""

from __future__ import annotations

import sqlite3

from aws_ops_daemon.db.sqlite_util import connect_sqlite
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LensSnapshotRecord:
    """Persisted lens snapshot metadata."""

    lens: str
    account_name: str
    region: str
    state: str
    collected_at: str


class Repository(ABC):
    """Persistence contract for storing normalized lens snapshots."""

    @abstractmethod
    def initialize(self) -> None:
        """Create required database structures."""

    @abstractmethod
    def list_snapshots(self, lens: str) -> list[LensSnapshotRecord]:
        """List stored snapshots for one lens."""


class SqliteRepository(Repository):
    """SQLite-backed repository scaffold."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def initialize(self) -> None:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        with connect_sqlite(self._database_path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS lens_snapshots (
                    lens TEXT NOT NULL,
                    account_name TEXT NOT NULL,
                    region TEXT NOT NULL,
                    state TEXT NOT NULL,
                    collected_at TEXT NOT NULL
                )
                """
            )

    def list_snapshots(self, lens: str) -> list[LensSnapshotRecord]:
        with connect_sqlite(self._database_path) as connection:
            rows = connection.execute(
                """
                SELECT lens, account_name, region, state, collected_at
                FROM lens_snapshots
                WHERE lens = ?
                ORDER BY collected_at DESC
                """,
                (lens,),
            ).fetchall()
        return [LensSnapshotRecord(*row) for row in rows]
