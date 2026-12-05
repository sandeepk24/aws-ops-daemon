"""SQLite persistence for storage optimization snapshots."""

from __future__ import annotations

import json
import sqlite3

from aws_ops_daemon.db.sqlite_util import connect_sqlite
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aws_ops_daemon.schemas.common import MissingDataState
from aws_ops_daemon.storage_opt.models import StorageOptimizationSnapshot


class StorageOptimizationRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def initialize(self) -> None:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        with connect_sqlite(self._database_path) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS storage_opt_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    state TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    coverage_json TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_storage_opt_snapshots_created
                    ON storage_opt_snapshots(created_at DESC);

                CREATE TABLE IF NOT EXISTS storage_opt_watermarks (
                    account_id TEXT NOT NULL,
                    region TEXT NOT NULL,
                    watermark TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, region)
                );
                """
            )

    def save_snapshot(self, snapshot: StorageOptimizationSnapshot) -> None:
        with connect_sqlite(self._database_path) as connection:
            connection.execute(
                """
                INSERT INTO storage_opt_snapshots (
                    snapshot_id, created_at, state, summary, metrics_json, coverage_json, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.snapshot_id,
                    snapshot.created_at.isoformat(),
                    snapshot.state.value,
                    snapshot.summary,
                    json.dumps(snapshot.metrics),
                    snapshot.coverage.model_dump_json(),
                    snapshot.model_dump_json(),
                ),
            )

    def get_snapshot(self, snapshot_id: str) -> StorageOptimizationSnapshot | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                "SELECT payload_json FROM storage_opt_snapshots WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
        if row is None:
            return None
        return StorageOptimizationSnapshot.model_validate_json(row[0])

    def latest_summary(self) -> dict[str, Any] | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT snapshot_id, created_at, state, summary, metrics_json
                FROM storage_opt_snapshots
                ORDER BY created_at DESC
                LIMIT 1
                """
            ).fetchone()
        if row is None:
            return None
        return {
            "snapshot_id": row[0],
            "created_at": row[1],
            "state": row[2],
            "summary": row[3],
            "metrics": json.loads(row[4]),
        }

    def get_watermark(self, account_id: str, region: str) -> datetime | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT watermark FROM storage_opt_watermarks
                WHERE account_id = ? AND region = ?
                """,
                (account_id, region),
            ).fetchone()
        if row is None:
            return None
        return datetime.fromisoformat(row[0])

    def set_watermark(self, account_id: str, region: str, watermark: datetime) -> None:
        stamp = watermark if watermark.tzinfo else watermark.replace(tzinfo=UTC)
        with connect_sqlite(self._database_path) as connection:
            connection.execute(
                """
                INSERT INTO storage_opt_watermarks (account_id, region, watermark, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(account_id, region) DO UPDATE SET
                    watermark = excluded.watermark,
                    updated_at = excluded.updated_at
                """,
                (account_id, region, stamp.isoformat(), datetime.now(UTC).isoformat()),
            )


def snapshot_state(has_data: bool, errors: list[str]) -> MissingDataState:
    if has_data and not errors:
        return MissingDataState.AVAILABLE
    if has_data and errors:
        return MissingDataState.PARTIAL
    if errors:
        return MissingDataState.ERROR
    return MissingDataState.MISSING
