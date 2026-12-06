"""Before/after optimization outcome tracking (projected vs realized).

Never auto-applies remediations. Operators record baselines and post-change
spend measurements; realized savings are computed only from explicit captures.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.db.sqlite_util import connect_sqlite, write_transaction
from aws_ops_daemon.schemas.common import MissingDataState


class OutcomeStatus(StrEnum):
    PLANNED = "planned"
    BASELINE_CAPTURED = "baseline_captured"
    MEASURED = "measured"
    INVALIDATED = "invalidated"


class OptimizationOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome_id: str
    finding_id: str | None = None
    rule_id: str | None = None
    title: str
    application: str | None = None
    model_id: str | None = None
    baseline_period_start: date | None = None
    baseline_period_end: date | None = None
    baseline_spend_usd: float | None = None
    post_period_start: date | None = None
    post_period_end: date | None = None
    post_spend_usd: float | None = None
    projected_savings_usd_low: float | None = None
    projected_savings_usd_high: float | None = None
    realized_savings_usd: float | None = None
    status: OutcomeStatus = OutcomeStatus.PLANNED
    evidence: dict[str, object] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class OptimizationOutcomesRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def initialize(self) -> None:
        with connect_sqlite(self._database_path) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS optimization_outcomes (
                    outcome_id TEXT PRIMARY KEY,
                    finding_id TEXT,
                    rule_id TEXT,
                    title TEXT NOT NULL,
                    application TEXT,
                    model_id TEXT,
                    baseline_period_start TEXT,
                    baseline_period_end TEXT,
                    baseline_spend_usd REAL,
                    post_period_start TEXT,
                    post_period_end TEXT,
                    post_spend_usd REAL,
                    projected_savings_usd_low REAL,
                    projected_savings_usd_high REAL,
                    realized_savings_usd REAL,
                    status TEXT NOT NULL,
                    evidence_json TEXT NOT NULL,
                    notes_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_optimization_outcomes_status
                    ON optimization_outcomes(status);
                CREATE INDEX IF NOT EXISTS idx_optimization_outcomes_finding
                    ON optimization_outcomes(finding_id);
                CREATE INDEX IF NOT EXISTS idx_optimization_outcomes_updated
                    ON optimization_outcomes(updated_at DESC);
                """
            )

    def upsert(self, outcome: OptimizationOutcome) -> None:
        payload = (
            outcome.outcome_id,
            outcome.finding_id,
            outcome.rule_id,
            outcome.title,
            outcome.application,
            outcome.model_id,
            outcome.baseline_period_start.isoformat() if outcome.baseline_period_start else None,
            outcome.baseline_period_end.isoformat() if outcome.baseline_period_end else None,
            outcome.baseline_spend_usd,
            outcome.post_period_start.isoformat() if outcome.post_period_start else None,
            outcome.post_period_end.isoformat() if outcome.post_period_end else None,
            outcome.post_spend_usd,
            outcome.projected_savings_usd_low,
            outcome.projected_savings_usd_high,
            outcome.realized_savings_usd,
            outcome.status.value,
            json.dumps(outcome.evidence),
            json.dumps(outcome.notes),
            outcome.created_at.isoformat(),
            outcome.updated_at.isoformat(),
        )
        with write_transaction(self._database_path) as connection:
            connection.execute(
                """
                INSERT INTO optimization_outcomes (
                    outcome_id, finding_id, rule_id, title, application, model_id,
                    baseline_period_start, baseline_period_end, baseline_spend_usd,
                    post_period_start, post_period_end, post_spend_usd,
                    projected_savings_usd_low, projected_savings_usd_high, realized_savings_usd,
                    status, evidence_json, notes_json, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(outcome_id) DO UPDATE SET
                    finding_id=excluded.finding_id,
                    rule_id=excluded.rule_id,
                    title=excluded.title,
                    application=excluded.application,
                    model_id=excluded.model_id,
                    baseline_period_start=excluded.baseline_period_start,
                    baseline_period_end=excluded.baseline_period_end,
                    baseline_spend_usd=excluded.baseline_spend_usd,
                    post_period_start=excluded.post_period_start,
                    post_period_end=excluded.post_period_end,
                    post_spend_usd=excluded.post_spend_usd,
                    projected_savings_usd_low=excluded.projected_savings_usd_low,
                    projected_savings_usd_high=excluded.projected_savings_usd_high,
                    realized_savings_usd=excluded.realized_savings_usd,
                    status=excluded.status,
                    evidence_json=excluded.evidence_json,
                    notes_json=excluded.notes_json,
                    updated_at=excluded.updated_at
                """,
                payload,
            )

    def list_outcomes(self, *, limit: int = 100) -> list[OptimizationOutcome]:
        with connect_sqlite(self._database_path) as connection:
            rows = connection.execute(
                """
                SELECT outcome_id, finding_id, rule_id, title, application, model_id,
                       baseline_period_start, baseline_period_end, baseline_spend_usd,
                       post_period_start, post_period_end, post_spend_usd,
                       projected_savings_usd_low, projected_savings_usd_high, realized_savings_usd,
                       status, evidence_json, notes_json, created_at, updated_at
                FROM optimization_outcomes
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [_row_to_outcome(row) for row in rows]

    def summary_metrics(self) -> dict[str, float]:
        outcomes = self.list_outcomes(limit=500)
        measured = [o for o in outcomes if o.status == OutcomeStatus.MEASURED]
        realized = [o.realized_savings_usd for o in measured if o.realized_savings_usd is not None]
        projected = [
            o.projected_savings_usd_high
            for o in outcomes
            if o.projected_savings_usd_high is not None
        ]
        return {
            "optimization_outcomes": float(len(outcomes)),
            "optimization_outcomes_measured": float(len(measured)),
            "realized_savings_usd_total": float(sum(realized)) if realized else 0.0,
            "projected_savings_high_tracked": float(sum(projected)) if projected else 0.0,
        }


def plan_outcome_from_finding(
    *,
    finding_id: str,
    rule_id: str,
    title: str,
    application: str | None,
    model_id: str | None,
    current_estimated_cost_usd: float | None,
    projected_savings_usd_low: float | None,
    projected_savings_usd_high: float | None,
) -> OptimizationOutcome:
    return OptimizationOutcome(
        outcome_id=str(uuid.uuid4()),
        finding_id=finding_id,
        rule_id=rule_id,
        title=title,
        application=application,
        model_id=model_id,
        baseline_spend_usd=current_estimated_cost_usd,
        projected_savings_usd_low=projected_savings_usd_low,
        projected_savings_usd_high=projected_savings_usd_high,
        status=OutcomeStatus.PLANNED,
        notes=[
            "Baseline/post spend must be captured explicitly; realized savings are never invented.",
            "Remediations are never auto-applied.",
        ],
    )


def capture_baseline(outcome: OptimizationOutcome, *, spend_usd: float, start: date, end: date) -> OptimizationOutcome:
    return outcome.model_copy(
        update={
            "baseline_spend_usd": spend_usd,
            "baseline_period_start": start,
            "baseline_period_end": end,
            "status": OutcomeStatus.BASELINE_CAPTURED,
            "updated_at": datetime.now(UTC),
        }
    )


def capture_post_change(
    outcome: OptimizationOutcome,
    *,
    spend_usd: float,
    start: date,
    end: date,
) -> OptimizationOutcome:
    realized = None
    if outcome.baseline_spend_usd is not None:
        realized = float(outcome.baseline_spend_usd) - float(spend_usd)
    return outcome.model_copy(
        update={
            "post_spend_usd": spend_usd,
            "post_period_start": start,
            "post_period_end": end,
            "realized_savings_usd": realized,
            "status": OutcomeStatus.MEASURED,
            "updated_at": datetime.now(UTC),
            "notes": list(outcome.notes)
            + [
                "Realized savings = baseline_spend - post_spend for the recorded windows only.",
            ],
        }
    )


def outcomes_state(outcomes: list[OptimizationOutcome]) -> MissingDataState:
    if not outcomes:
        return MissingDataState.MISSING
    if any(o.status == OutcomeStatus.MEASURED for o in outcomes):
        return MissingDataState.AVAILABLE
    return MissingDataState.PARTIAL


def _row_to_outcome(row: tuple) -> OptimizationOutcome:
    return OptimizationOutcome(
        outcome_id=row[0],
        finding_id=row[1],
        rule_id=row[2],
        title=row[3],
        application=row[4],
        model_id=row[5],
        baseline_period_start=date.fromisoformat(row[6]) if row[6] else None,
        baseline_period_end=date.fromisoformat(row[7]) if row[7] else None,
        baseline_spend_usd=row[8],
        post_period_start=date.fromisoformat(row[9]) if row[9] else None,
        post_period_end=date.fromisoformat(row[10]) if row[10] else None,
        post_spend_usd=row[11],
        projected_savings_usd_low=row[12],
        projected_savings_usd_high=row[13],
        realized_savings_usd=row[14],
        status=OutcomeStatus(row[15]),
        evidence=json.loads(row[16] or "{}"),
        notes=json.loads(row[17] or "[]"),
        created_at=datetime.fromisoformat(row[18]),
        updated_at=datetime.fromisoformat(row[19]),
    )
