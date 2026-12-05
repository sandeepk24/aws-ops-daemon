"""SQLite persistence for timestamped inventory snapshots."""

from __future__ import annotations

import json
import sqlite3

from aws_ops_daemon.db.sqlite_util import connect_sqlite
from pathlib import Path

from aws_ops_daemon.inventory.models import (
    DependencyEdge,
    InventoryResource,
    InventorySnapshot,
)
from aws_ops_daemon.schemas.common import MissingDataState


class InventoryRepository:
    """Persist and load inventory snapshots without mutating AWS resources."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def initialize(self) -> None:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        with connect_sqlite(self._database_path) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS inventory_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    state TEXT NOT NULL,
                    read_only INTEGER NOT NULL,
                    summary_json TEXT NOT NULL,
                    errors_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS inventory_resources (
                    snapshot_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    arn TEXT,
                    name TEXT,
                    account_id TEXT NOT NULL,
                    account_name TEXT NOT NULL,
                    region TEXT NOT NULL,
                    service TEXT NOT NULL,
                    status TEXT,
                    tags_json TEXT NOT NULL,
                    capabilities_json TEXT NOT NULL,
                    attributes_json TEXT NOT NULL,
                    discovered_at TEXT NOT NULL,
                    PRIMARY KEY (snapshot_id, resource_id),
                    FOREIGN KEY (snapshot_id) REFERENCES inventory_snapshots(snapshot_id)
                );

                CREATE TABLE IF NOT EXISTS inventory_edges (
                    snapshot_id TEXT NOT NULL,
                    edge_id TEXT NOT NULL,
                    source_resource_id TEXT NOT NULL,
                    target_resource_id TEXT NOT NULL,
                    relationship_type TEXT NOT NULL,
                    confidence TEXT NOT NULL,
                    evidence TEXT NOT NULL,
                    attributes_json TEXT NOT NULL,
                    PRIMARY KEY (snapshot_id, edge_id),
                    FOREIGN KEY (snapshot_id) REFERENCES inventory_snapshots(snapshot_id)
                );

                CREATE TABLE IF NOT EXISTS inventory_target_results (
                    snapshot_id TEXT NOT NULL,
                    account_id TEXT NOT NULL,
                    account_name TEXT NOT NULL,
                    region TEXT NOT NULL,
                    state TEXT NOT NULL,
                    regional_availability_json TEXT NOT NULL,
                    errors_json TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL,
                    PRIMARY KEY (snapshot_id, account_id, region),
                    FOREIGN KEY (snapshot_id) REFERENCES inventory_snapshots(snapshot_id)
                );

                CREATE INDEX IF NOT EXISTS idx_inventory_resources_kind
                    ON inventory_resources(kind);
                CREATE INDEX IF NOT EXISTS idx_inventory_edges_confidence
                    ON inventory_edges(confidence);
                """
            )

    def save_snapshot(self, snapshot: InventorySnapshot) -> None:
        with connect_sqlite(self._database_path) as connection:
            connection.execute(
                """
                INSERT INTO inventory_snapshots (
                    snapshot_id, created_at, state, read_only, summary_json, errors_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.snapshot_id,
                    snapshot.created_at.isoformat(),
                    snapshot.state.value,
                    1 if snapshot.read_only else 0,
                    json.dumps(snapshot.summary),
                    json.dumps([error.model_dump(mode="json") for error in snapshot.errors]),
                ),
            )
            connection.executemany(
                """
                INSERT INTO inventory_resources (
                    snapshot_id, resource_id, kind, arn, name, account_id, account_name,
                    region, service, status, tags_json, capabilities_json, attributes_json,
                    discovered_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        snapshot.snapshot_id,
                        resource.resource_id,
                        resource.kind.value,
                        resource.arn,
                        resource.name,
                        resource.account_id,
                        resource.account_name,
                        resource.region,
                        resource.service,
                        resource.status,
                        json.dumps(resource.tags),
                        json.dumps(resource.capabilities),
                        json.dumps(resource.attributes),
                        resource.discovered_at.isoformat(),
                    )
                    for resource in snapshot.resources
                ],
            )
            connection.executemany(
                """
                INSERT INTO inventory_edges (
                    snapshot_id, edge_id, source_resource_id, target_resource_id,
                    relationship_type, confidence, evidence, attributes_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        snapshot.snapshot_id,
                        edge.edge_id,
                        edge.source_resource_id,
                        edge.target_resource_id,
                        edge.relationship_type.value,
                        edge.confidence.value,
                        edge.evidence,
                        json.dumps(edge.attributes),
                    )
                    for edge in snapshot.edges
                ],
            )
            connection.executemany(
                """
                INSERT INTO inventory_target_results (
                    snapshot_id, account_id, account_name, region, state,
                    regional_availability_json, errors_json, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        snapshot.snapshot_id,
                        target.account_id,
                        target.account_name,
                        target.region,
                        target.state.value,
                        json.dumps(
                            {key: value.value for key, value in target.regional_availability.items()}
                        ),
                        json.dumps([error.model_dump(mode="json") for error in target.errors]),
                        target.started_at.isoformat(),
                        target.finished_at.isoformat(),
                    )
                    for target in snapshot.targets
                ],
            )

    def latest_snapshot_summary(self) -> dict[str, object] | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT snapshot_id, created_at, state, summary_json
                FROM inventory_snapshots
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
            "summary": json.loads(row[3]),
        }

    def list_resources(self, snapshot_id: str) -> list[InventoryResource]:
        with connect_sqlite(self._database_path) as connection:
            rows = connection.execute(
                """
                SELECT resource_id, kind, arn, name, account_id, account_name, region, service,
                       status, tags_json, capabilities_json, attributes_json, discovered_at
                FROM inventory_resources
                WHERE snapshot_id = ?
                ORDER BY kind, name
                """,
                (snapshot_id,),
            ).fetchall()
        return [
            InventoryResource(
                resource_id=row[0],
                kind=row[1],
                arn=row[2],
                name=row[3],
                account_id=row[4],
                account_name=row[5],
                region=row[6],
                service=row[7],
                status=row[8],
                tags=json.loads(row[9]),
                capabilities=json.loads(row[10]),
                attributes=json.loads(row[11]),
                discovered_at=row[12],
            )
            for row in rows
        ]

    def list_edges(self, snapshot_id: str) -> list[DependencyEdge]:
        with connect_sqlite(self._database_path) as connection:
            rows = connection.execute(
                """
                SELECT edge_id, source_resource_id, target_resource_id, relationship_type,
                       confidence, evidence, attributes_json
                FROM inventory_edges
                WHERE snapshot_id = ?
                """,
                (snapshot_id,),
            ).fetchall()
        return [
            DependencyEdge(
                edge_id=row[0],
                source_resource_id=row[1],
                target_resource_id=row[2],
                relationship_type=row[3],
                confidence=row[4],
                evidence=row[5],
                attributes=json.loads(row[6]),
            )
            for row in rows
        ]

    def get_snapshot_state(self, snapshot_id: str) -> MissingDataState | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                "SELECT state FROM inventory_snapshots WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
        if row is None:
            return None
        return MissingDataState(row[0])
