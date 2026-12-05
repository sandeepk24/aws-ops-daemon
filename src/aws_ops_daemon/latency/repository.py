"""SQLite persistence for latency / performance snapshots and watermarks."""

from __future__ import annotations

import json
import sqlite3

from aws_ops_daemon.db.sqlite_util import connect_sqlite
from datetime import UTC, datetime
from pathlib import Path

from aws_ops_daemon.latency.models import LatencySnapshot
from aws_ops_daemon.schemas.common import MissingDataState


class LatencyRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def initialize(self) -> None:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        with connect_sqlite(self._database_path) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS latency_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    state TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    query_cost_json TEXT,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_latency_snapshots_created
                    ON latency_snapshots(created_at DESC);

                CREATE TABLE IF NOT EXISTS latency_watermarks (
                    account_id TEXT NOT NULL,
                    region TEXT NOT NULL,
                    watermark TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, region)
                );
                """
            )

    def save_snapshot(self, snapshot: LatencySnapshot) -> None:
        with connect_sqlite(self._database_path) as connection:
            connection.execute(
                """
                INSERT INTO latency_snapshots (
                    snapshot_id, created_at, state, summary, metrics_json, query_cost_json, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.snapshot_id,
                    snapshot.created_at.isoformat(),
                    snapshot.state.value,
                    snapshot.summary,
                    json.dumps(snapshot.metrics),
                    snapshot.query_cost.model_dump_json() if snapshot.query_cost else None,
                    snapshot.model_dump_json(),
                ),
            )

    def latest_summary(self) -> dict[str, object] | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT snapshot_id, created_at, state, summary, metrics_json
                FROM latency_snapshots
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

    def get_snapshot(self, snapshot_id: str) -> LatencySnapshot | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                "SELECT payload_json FROM latency_snapshots WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
        if row is None:
            return None
        return LatencySnapshot.model_validate_json(row[0])

    def latest_state(self) -> MissingDataState | None:
        summary = self.latest_summary()
        if summary is None:
            return None
        return MissingDataState(str(summary["state"]))

    def get_watermark(self, account_id: str, region: str) -> datetime | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT watermark FROM latency_watermarks
                WHERE account_id = ? AND region = ?
                """,
                (account_id, region),
            ).fetchone()
        if row is None:
            return None
        return datetime.fromisoformat(row[0])

    def set_watermark(self, account_id: str, region: str, watermark: datetime) -> None:
        with connect_sqlite(self._database_path) as connection:
            connection.execute(
                """
                INSERT INTO latency_watermarks (account_id, region, watermark, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(account_id, region) DO UPDATE SET
                    watermark = excluded.watermark,
                    updated_at = excluded.updated_at
                """,
                (
                    account_id,
                    region,
                    watermark.isoformat(),
                    datetime.now(UTC).isoformat(),
                ),
            )
