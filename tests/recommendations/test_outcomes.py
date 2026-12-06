"""Tests for before/after optimization outcome tracking."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from aws_ops_daemon.db.sqlite_util import connect_sqlite, executemany_batched, write_transaction
from aws_ops_daemon.recommendations.outcomes import (
    OutcomeStatus,
    OptimizationOutcomesRepository,
    capture_baseline,
    capture_post_change,
    plan_outcome_from_finding,
)


def test_plan_baseline_and_realized_savings(tmp_path: Path) -> None:
    db = tmp_path / "outcomes.sqlite3"
    repo = OptimizationOutcomesRepository(db)
    repo.initialize()

    planned = plan_outcome_from_finding(
        finding_id="f-1",
        rule_id="excessive_prompt_tokens",
        title="Trim prompt",
        application="claims-assistant",
        model_id="anthropic.claude-3-5-sonnet",
        current_estimated_cost_usd=1000.0,
        projected_savings_usd_low=100.0,
        projected_savings_usd_high=300.0,
    )
    assert planned.status == OutcomeStatus.PLANNED

    baseline = capture_baseline(
        planned,
        spend_usd=1000.0,
        start=date(2026, 11, 1),
        end=date(2026, 11, 30),
    )
    assert baseline.status == OutcomeStatus.BASELINE_CAPTURED

    measured = capture_post_change(
        baseline,
        spend_usd=720.0,
        start=date(2026, 12, 1),
        end=date(2026, 12, 31),
    )
    assert measured.status == OutcomeStatus.MEASURED
    assert measured.realized_savings_usd == 280.0

    repo.upsert(measured)
    listed = repo.list_outcomes()
    assert len(listed) == 1
    assert listed[0].realized_savings_usd == 280.0
    metrics = repo.summary_metrics()
    assert metrics["optimization_outcomes_measured"] == 1.0
    assert metrics["realized_savings_usd_total"] == 280.0


def test_write_transaction_and_batched_inserts(tmp_path: Path) -> None:
    db = tmp_path / "batch.sqlite3"
    with write_transaction(db) as conn:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, value TEXT)")
        written = executemany_batched(
            conn,
            "INSERT INTO items(value) VALUES (?)",
            [(f"v-{i}",) for i in range(1200)],
            batch_size=400,
        )
        assert written == 1200
    with connect_sqlite(db) as conn:
        count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert count == 1200
    assert str(mode).lower() == "wal"
