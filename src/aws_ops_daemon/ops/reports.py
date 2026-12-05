"""Daily anomaly and weekly optimization report generators."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.finops.repository import FinOpsRepository
from aws_ops_daemon.ops.publisher import AtomicPublisher
from aws_ops_daemon.ops.sanitize import sanitize_text
from aws_ops_daemon.recommendations.engine.context import build_context
from aws_ops_daemon.recommendations.engine.service import RecommendationEngineService


def _merge_metrics(db_path: Path) -> dict[str, float]:
    metrics: dict[str, float] = {}
    repo = FinOpsRepository(db_path)
    repo.initialize()
    summary = repo.latest_summary()
    if summary and isinstance(summary.get("metrics"), dict):
        for key, value in summary["metrics"].items():
            if isinstance(value, (int, float)):
                metrics[str(key)] = float(value)
    return metrics


def generate_daily_anomaly_report(config: AppConfig) -> dict[str, Any]:
    repo = FinOpsRepository(config.storage.sqlite_path)
    repo.initialize()
    summary = repo.latest_summary()
    anomalies: list[dict[str, Any]] = []
    state = "MISSING"
    snapshot_id = None
    if summary:
        state = str(summary["state"])
        snapshot_id = summary.get("snapshot_id")
        snap = repo.get_snapshot(str(snapshot_id)) if snapshot_id else None
        if snap:
            for item in snap.anomalies:
                anomalies.append(
                    {
                        "anomaly_id": item.anomaly_id,
                        "type": item.anomaly_type,
                        "severity": item.severity,
                        "message": sanitize_text(item.message),
                        "amount_usd": item.amount_usd,
                        "cost_basis": "actual",
                    }
                )
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    report = {
        "report_type": "daily_anomaly",
        "generated_at": datetime.now(UTC).isoformat(),
        "state": state,
        "snapshot_id": snapshot_id,
        "anomaly_count": len(anomalies),
        "anomalies": anomalies,
        "notes": [
            "Amounts labeled actual when sourced from FinOps CE/CUR anomalies.",
            "Credentials are never embedded in reports.",
        ],
    }
    publisher = AtomicPublisher(config.ops.staging_dir, config.ops.published_dir)
    published = publisher.publish_json(f"daily/anomaly-{stamp}.json", report)
    md_lines = [
        f"# Daily anomaly report ({stamp})",
        "",
        f"- State: `{state}`",
        f"- Anomalies: {len(anomalies)}",
        f"- Snapshot: `{snapshot_id}`",
        "",
    ]
    for row in anomalies:
        md_lines.append(
            f"- [{row['severity']}] {row['type']}: {row['message']} "
            f"(usd={row['amount_usd']}, basis={row['cost_basis']})"
        )
    md_path = publisher.publish_text(f"daily/anomaly-{stamp}.md", "\n".join(md_lines) + "\n")
    # Also copy into report_dir for operators.
    config.ops.report_dir.mkdir(parents=True, exist_ok=True)
    (config.ops.report_dir / f"anomaly-{stamp}.md").write_text(md_path.read_text())
    report["published_json"] = str(published)
    report["published_markdown"] = str(md_path)
    return report


def generate_weekly_optimization_report(config: AppConfig) -> dict[str, Any]:
    metrics = _merge_metrics(config.storage.sqlite_path)
    engine = RecommendationEngineService(settings=config.recommendation_engine)
    ranked = engine.evaluate(build_context(metrics=metrics))
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    findings = [
        {
            "finding_id": f.finding_id,
            "severity": f.severity.value,
            "title": f.title,
            "confidence": f.confidence.value,
            "projected_savings_low": f.projected_savings_usd_low,
            "projected_savings_high": f.projected_savings_usd_high,
            "allocated_savings_usd": f.allocated_savings_usd,
            "savings_guaranteed": False,
        }
        for f in ranked.findings
    ]
    report = {
        "report_type": "weekly_optimization",
        "generated_at": datetime.now(UTC).isoformat(),
        "ruleset_version": ranked.ruleset_version,
        "finding_count": len(findings),
        "total_allocated_savings_usd": ranked.total_allocated_savings_usd,
        "findings": findings,
        "what_if": [
            {
                "scenario": w.scenario.value,
                "projected_savings_low": w.projected_savings_usd_low,
                "projected_savings_high": w.projected_savings_usd_high,
                "savings_guaranteed": False,
            }
            for w in ranked.what_if_results
        ],
        "notes": [
            "Projected savings are conservative ranges only — never guaranteed.",
            "Remediations are never auto-applied.",
            "Do not double-count what-if results with allocated finding savings.",
        ],
    }
    publisher = AtomicPublisher(config.ops.staging_dir, config.ops.published_dir)
    published = publisher.publish_json(f"weekly/optimization-{stamp}.json", report)
    md = [
        f"# Weekly optimization report ({stamp})",
        "",
        f"- Findings: {len(findings)}",
        f"- Allocated projected savings: {ranked.total_allocated_savings_usd}",
        f"- Ruleset: {ranked.ruleset_id} v{ranked.ruleset_version}",
        "",
        "## Findings",
    ]
    for f in findings:
        md.append(
            f"- [{f['severity']}] {f['title']} confidence={f['confidence']} "
            f"savings={f['projected_savings_low']}-{f['projected_savings_high']} "
            f"(guaranteed=false)"
        )
    md_path = publisher.publish_text(
        f"weekly/optimization-{stamp}.md", "\n".join(md) + "\n"
    )
    config.ops.report_dir.mkdir(parents=True, exist_ok=True)
    (config.ops.report_dir / f"optimization-{stamp}.md").write_text(md_path.read_text())
    report["published_json"] = str(published)
    report["published_markdown"] = str(md_path)
    return report
