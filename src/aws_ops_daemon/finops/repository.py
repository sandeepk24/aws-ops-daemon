"""SQLite persistence for Bedrock FinOps snapshots."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from aws_ops_daemon.db.migrations import ensure_schema
from aws_ops_daemon.db.sqlite_util import connect_sqlite
from aws_ops_daemon.finops.models import CostLineItem, FinOpsSnapshot
from aws_ops_daemon.schemas.common import MissingDataState

_FINOPS_NAMESPACE = "finops"


def _migration_v1_cost_rows(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS finops_cost_rows (
            snapshot_id TEXT NOT NULL,
            line_id TEXT NOT NULL,
            period TEXT,
            period_start TEXT,
            period_end TEXT,
            account_id TEXT,
            region TEXT,
            model TEXT,
            application TEXT,
            inference_profile TEXT,
            usage_type TEXT,
            operation TEXT,
            category TEXT,
            usage_mode TEXT,
            token_kind TEXT,
            basis TEXT,
            evidence_source TEXT,
            amount_usd REAL NOT NULL,
            usage_quantity REAL,
            usage_unit TEXT,
            PRIMARY KEY (snapshot_id, line_id)
        );
        CREATE INDEX IF NOT EXISTS idx_finops_cost_rows_model
            ON finops_cost_rows(snapshot_id, model);
        CREATE INDEX IF NOT EXISTS idx_finops_cost_rows_app
            ON finops_cost_rows(snapshot_id, application);
        CREATE INDEX IF NOT EXISTS idx_finops_cost_rows_account_region
            ON finops_cost_rows(snapshot_id, account_id, region);
        CREATE INDEX IF NOT EXISTS idx_finops_cost_rows_category_mode
            ON finops_cost_rows(snapshot_id, category, usage_mode);
        CREATE INDEX IF NOT EXISTS idx_finops_cost_rows_period
            ON finops_cost_rows(snapshot_id, period, period_start);
        """
    )


_FINOPS_MIGRATIONS = (
    (1, "finops_cost_rows", _migration_v1_cost_rows),
)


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
            ensure_schema(connection, namespace=_FINOPS_NAMESPACE, migrations=_FINOPS_MIGRATIONS)

    def save_snapshot(self, snapshot: FinOpsSnapshot) -> None:
        with connect_sqlite(self._database_path) as connection:
            ensure_schema(connection, namespace=_FINOPS_NAMESPACE, migrations=_FINOPS_MIGRATIONS)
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
            self._insert_cost_rows(connection, snapshot.snapshot_id, snapshot.line_items)
            connection.commit()

    def _insert_cost_rows(
        self,
        connection: sqlite3.Connection,
        snapshot_id: str,
        line_items: list[CostLineItem],
    ) -> None:
        if not line_items:
            return
        rows = [
            (
                snapshot_id,
                item.line_id,
                item.period.value,
                item.period_start.isoformat(),
                item.period_end.isoformat(),
                item.account_id,
                item.region,
                item.model,
                item.application,
                item.inference_profile,
                item.usage_type,
                item.operation,
                item.category.value,
                item.usage_mode.value,
                item.token_kind.value,
                item.basis.value,
                item.evidence_source.value,
                item.amount_usd,
                item.usage_quantity,
                item.usage_unit,
            )
            for item in line_items
        ]
        connection.executemany(
            """
            INSERT OR REPLACE INTO finops_cost_rows (
                snapshot_id, line_id, period, period_start, period_end,
                account_id, region, model, application, inference_profile,
                usage_type, operation, category, usage_mode, token_kind,
                basis, evidence_source, amount_usd, usage_quantity, usage_unit
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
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

    def query_cost_rows(
        self,
        snapshot_id: str,
        *,
        model: str | None = None,
        application: str | None = None,
        account_id: str | None = None,
        region: str | None = None,
        limit: int = 5000,
    ) -> list[dict[str, object]]:
        """Indexed query path for large snapshots; empty if migration not applied yet."""
        clauses = ["snapshot_id = ?"]
        params: list[object] = [snapshot_id]
        if model:
            clauses.append("model = ?")
            params.append(model)
        if application:
            clauses.append("application = ?")
            params.append(application)
        if account_id:
            clauses.append("account_id = ?")
            params.append(account_id)
        if region:
            clauses.append("region = ?")
            params.append(region)
        params.append(limit)
        sql = (
            "SELECT line_id, period, period_start, period_end, account_id, region, model, "
            "application, inference_profile, category, usage_mode, token_kind, basis, "
            "evidence_source, amount_usd, usage_quantity "
            f"FROM finops_cost_rows WHERE {' AND '.join(clauses)} "
            "ORDER BY amount_usd DESC LIMIT ?"
        )
        with connect_sqlite(self._database_path) as connection:
            try:
                rows = connection.execute(sql, params).fetchall()
            except sqlite3.OperationalError:
                return []
        keys = [
            "line_id",
            "period",
            "period_start",
            "period_end",
            "account_id",
            "region",
            "model",
            "application",
            "inference_profile",
            "category",
            "usage_mode",
            "token_kind",
            "basis",
            "evidence_source",
            "amount_usd",
            "usage_quantity",
        ]
        return [dict(zip(keys, row, strict=False)) for row in rows]

    def latest_state(self) -> MissingDataState | None:
        summary = self.latest_summary()
        if summary is None:
            return None
        return MissingDataState(str(summary["state"]))
