"""SQLite persistence for Bedrock FinOps snapshots."""

from __future__ import annotations

import json
import sqlite3

from aws_ops_daemon.db.sqlite_util import connect_sqlite
from pathlib import Path

from aws_ops_daemon.finops.models import FinOpsSnapshot
from aws_ops_daemon.schemas.common import MissingDataState


class FinOpsRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def initialize(self) -> None:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        with connect_sqlite(self._database_path) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS finops_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    state TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    dedup_report_json TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_finops_snapshots_created
                    ON finops_snapshots(created_at DESC);
                """
            )

    def save_snapshot(self, snapshot: FinOpsSnapshot) -> None:
        with connect_sqlite(self._database_path) as connection:
            connection.execute(
                """
                INSERT INTO finops_snapshots (
                    snapshot_id, created_at, state, summary, metrics_json, dedup_report_json, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.snapshot_id,
                    snapshot.created_at.isoformat(),
                    snapshot.state.value,
                    snapshot.summary,
                    json.dumps(snapshot.metrics),
                    json.dumps(snapshot.dedup_report),
                    snapshot.model_dump_json(),
                ),
            )

    def latest_summary(self) -> dict[str, object] | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT snapshot_id, created_at, state, summary, metrics_json
                FROM finops_snapshots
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

    def get_snapshot(self, snapshot_id: str) -> FinOpsSnapshot | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                "SELECT payload_json FROM finops_snapshots WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
        if row is None:
            return None
        return FinOpsSnapshot.model_validate_json(row[0])

    def latest_state(self) -> MissingDataState | None:
        summary = self.latest_summary()
        if summary is None:
            return None
        return MissingDataState(str(summary["state"]))
