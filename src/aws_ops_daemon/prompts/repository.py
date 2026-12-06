"""SQLite persistence for prompt analytics snapshots and redacted invocation rows."""

from __future__ import annotations

import json
import sqlite3

from aws_ops_daemon.db.sqlite_util import connect_sqlite
from datetime import UTC, datetime
from pathlib import Path

from aws_ops_daemon.prompts.models import NormalizedInvocationRecord, PromptAnalyticsSnapshot
from aws_ops_daemon.schemas.common import MissingDataState


class PromptAnalyticsRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def initialize(self) -> None:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        with connect_sqlite(self._database_path) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS prompt_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    state TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    coverage_json TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_prompt_snapshots_created
                    ON prompt_snapshots(created_at DESC);

                CREATE TABLE IF NOT EXISTS prompt_invocation_records (
                    record_id TEXT PRIMARY KEY,
                    snapshot_id TEXT NOT NULL,
                    request_id TEXT,
                    model_id TEXT,
                    operation TEXT,
                    timestamp TEXT NOT NULL,
                    account_id TEXT,
                    region TEXT,
                    principal_fingerprint TEXT,
                    principal_kind TEXT,
                    application TEXT,
                    input_tokens INTEGER,
                    output_tokens INTEGER,
                    cache_read_tokens INTEGER,
                    cache_write_tokens INTEGER,
                    latency_ms REAL,
                    system_prompt_chars INTEGER,
                    history_message_count INTEGER,
                    history_chars INTEGER,
                    user_prompt_chars INTEGER,
                    output_chars INTEGER,
                    tool_definition_count INTEGER,
                    tool_result_chars INTEGER,
                    rag_context_chars INTEGER,
                    prompt_fingerprint TEXT,
                    prompt_prefix_fingerprint TEXT,
                    prompt_template_fingerprint TEXT,
                    full_request_fingerprint TEXT,
                    estimated_usd REAL,
                    source_kind TEXT,
                    source_location TEXT,
                    schema_adapter TEXT,
                    content_policy TEXT,
                    redacted_preview TEXT,
                    raw_content_persisted INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY(snapshot_id) REFERENCES prompt_snapshots(snapshot_id)
                );

                CREATE TABLE IF NOT EXISTS prompt_watermarks (
                    account_id TEXT NOT NULL,
                    region TEXT NOT NULL,
                    watermark TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, region)
                );
                """
            )
            # Migrate additive columns before creating indexes that depend on them.
            self._ensure_columns(
                connection,
                "prompt_invocation_records",
                {
                    "session_id": "TEXT",
                    "prompt_template_id": "TEXT",
                    "knowledge_base_id": "TEXT",
                    "input_token_basis": "TEXT",
                    "output_token_basis": "TEXT",
                    "context_components_json": "TEXT",
                    "estimated_input_cost_usd": "REAL",
                    "estimated_output_cost_usd": "REAL",
                    "estimated_cache_read_cost_usd": "REAL",
                    "estimated_cache_write_cost_usd": "REAL",
                },
            )
            connection.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_prompt_records_template
                    ON prompt_invocation_records(prompt_template_fingerprint);
                CREATE INDEX IF NOT EXISTS idx_prompt_records_prefix
                    ON prompt_invocation_records(prompt_prefix_fingerprint);
                CREATE INDEX IF NOT EXISTS idx_prompt_records_principal
                    ON prompt_invocation_records(principal_fingerprint);
                CREATE INDEX IF NOT EXISTS idx_prompt_records_session
                    ON prompt_invocation_records(session_id);
                CREATE INDEX IF NOT EXISTS idx_prompt_records_template_id
                    ON prompt_invocation_records(prompt_template_id);
                CREATE INDEX IF NOT EXISTS idx_prompt_records_application
                    ON prompt_invocation_records(application);
                CREATE INDEX IF NOT EXISTS idx_prompt_records_knowledge_base
                    ON prompt_invocation_records(knowledge_base_id);
                """
            )

    @staticmethod
    def _ensure_columns(
        connection: sqlite3.Connection,
        table: str,
        columns: dict[str, str],
    ) -> None:
        existing = {
            row[1]
            for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for name, col_type in columns.items():
            if name not in existing:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {col_type}")

    def save_snapshot(self, snapshot: PromptAnalyticsSnapshot) -> None:
        # Safety: drop raw-persisted rows that lack a redacted preview (no-op filter was a bug).
        safe_records = [
            record
            for record in snapshot.records
            if (not record.raw_content_persisted) or (record.redacted_preview is not None)
        ]
        for record in safe_records:
            if record.principal_arn is not None:
                record.principal_arn = None
        safe_snapshot = snapshot.model_copy(update={"records": safe_records})
        with connect_sqlite(self._database_path) as connection:
            connection.execute(
                """
                INSERT INTO prompt_snapshots (
                    snapshot_id, created_at, state, summary, metrics_json, coverage_json, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    safe_snapshot.snapshot_id,
                    safe_snapshot.created_at.isoformat(),
                    safe_snapshot.state.value,
                    safe_snapshot.summary,
                    json.dumps(safe_snapshot.metrics),
                    safe_snapshot.coverage.model_dump_json(),
                    safe_snapshot.model_dump_json(),
                ),
            )
            for record in safe_records:
                self._insert_record(connection, safe_snapshot.snapshot_id, record)

    def _insert_record(
        self,
        connection: sqlite3.Connection,
        snapshot_id: str,
        record: NormalizedInvocationRecord,
    ) -> None:
        connection.execute(
            """
            INSERT OR REPLACE INTO prompt_invocation_records (
                record_id, snapshot_id, request_id, session_id, prompt_template_id,
                knowledge_base_id,
                model_id, operation, timestamp,
                account_id, region, principal_fingerprint, principal_kind, application,
                input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
                input_token_basis, output_token_basis, context_components_json, latency_ms,
                system_prompt_chars, history_message_count, history_chars, user_prompt_chars,
                output_chars, tool_definition_count, tool_result_chars, rag_context_chars,
                prompt_fingerprint, prompt_prefix_fingerprint, prompt_template_fingerprint,
                full_request_fingerprint, estimated_usd,
                estimated_input_cost_usd, estimated_output_cost_usd,
                estimated_cache_read_cost_usd, estimated_cache_write_cost_usd,
                source_kind, source_location,
                schema_adapter, content_policy, redacted_preview, raw_content_persisted
            ) VALUES (
                ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
            )
            """,
            (
                record.record_id,
                snapshot_id,
                record.request_id,
                record.session_id,
                record.prompt_template_id,
                record.knowledge_base_id,
                record.model_id,
                record.operation.value,
                record.timestamp.isoformat(),
                record.account_id,
                record.region,
                record.principal_fingerprint,
                record.principal_kind.value,
                record.application,
                record.input_tokens,
                record.output_tokens,
                record.cache_read_tokens,
                record.cache_write_tokens,
                record.input_token_basis.value,
                record.output_token_basis.value,
                (
                    record.context_components.model_dump_json()
                    if record.context_components is not None
                    else None
                ),
                record.latency_ms,
                record.system_prompt_chars,
                record.history_message_count,
                record.history_chars,
                record.user_prompt_chars,
                record.output_chars,
                record.tool_definition_count,
                record.tool_result_chars,
                record.rag_context_chars,
                record.prompt_fingerprint,
                record.prompt_prefix_fingerprint,
                record.prompt_template_fingerprint,
                record.full_request_fingerprint,
                record.estimated_usd,
                record.estimated_input_cost_usd,
                record.estimated_output_cost_usd,
                record.estimated_cache_read_cost_usd,
                record.estimated_cache_write_cost_usd,
                record.source_kind.value,
                record.source_location,
                record.schema_adapter,
                record.content_policy.value,
                record.redacted_preview,
                1 if record.raw_content_persisted else 0,
            ),
        )

    def latest_summary(self) -> dict[str, object] | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT snapshot_id, created_at, state, summary, metrics_json
                FROM prompt_snapshots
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

    def get_snapshot(self, snapshot_id: str) -> PromptAnalyticsSnapshot | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                "SELECT payload_json FROM prompt_snapshots WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
        if row is None:
            return None
        return PromptAnalyticsSnapshot.model_validate_json(row[0])

    def latest_state(self) -> MissingDataState | None:
        summary = self.latest_summary()
        if summary is None:
            return None
        return MissingDataState(str(summary["state"]))

    def get_watermark(self, account_id: str, region: str) -> datetime | None:
        with connect_sqlite(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT watermark FROM prompt_watermarks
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
                INSERT INTO prompt_watermarks (account_id, region, watermark, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(account_id, region) DO UPDATE SET
                    watermark = excluded.watermark,
                    updated_at = excluded.updated_at
                """,
                (account_id, region, watermark.isoformat(), datetime.now(UTC).isoformat()),
            )
