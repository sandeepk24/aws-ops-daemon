"""Model-level and application-level latency bottleneck findings."""

from __future__ import annotations

import uuid

from aws_ops_daemon.config.models import LatencySettings
from aws_ops_daemon.latency.models import (
    LatencyBottleneckFinding,
    LatencyComponent,
    PerformanceRates,
    SpanLatencyBreakdown,
)


def detect_latency_bottlenecks(
    rates: list[PerformanceRates],
    span_breakdowns: list[SpanLatencyBreakdown],
    settings: LatencySettings,
) -> list[LatencyBottleneckFinding]:
    findings: list[LatencyBottleneckFinding] = []
    findings.extend(_model_metric_bottlenecks(rates, settings))
    findings.extend(_application_metric_bottlenecks(rates, settings))
    findings.extend(_span_component_bottlenecks(span_breakdowns, settings))
    return findings


def _model_metric_bottlenecks(
    rates: list[PerformanceRates],
    settings: LatencySettings,
) -> list[LatencyBottleneckFinding]:
    findings: list[LatencyBottleneckFinding] = []
    for row in rates:
        if not row.model_id or row.model_id == "unknown-model":
            continue
        if row.latency_p95_ms is not None and row.latency_p95_ms >= settings.high_latency_p95_ms_threshold:
            findings.append(
                LatencyBottleneckFinding(
                    finding_id=str(uuid.uuid4()),
                    scope="model",
                    subject=row.model_id,
                    component=LatencyComponent.MODEL,
                    severity="high" if row.latency_p95_ms >= settings.high_latency_p95_ms_threshold * 2 else "medium",
                    message=(
                        f"Model {row.model_id} window P95 latency is {row.latency_p95_ms:.1f}ms "
                        f"(threshold {settings.high_latency_p95_ms_threshold:.1f}ms)."
                    ),
                    latency_ms=row.latency_p95_ms,
                    evidence={
                        "grain_key": row.grain_key,
                        "latency_p50_ms": row.latency_p50_ms,
                        "latency_p99_ms": row.latency_p99_ms,
                        "ttft_p95_ms": row.ttft_p95_ms,
                        "invocations": row.invocations,
                        "percentile_note": row.evidence.get("latency_percentile_note"),
                    },
                )
            )
        if row.throttle_rate is not None and row.throttle_rate >= settings.high_throttle_rate_threshold:
            findings.append(
                LatencyBottleneckFinding(
                    finding_id=str(uuid.uuid4()),
                    scope="model",
                    subject=row.model_id,
                    component=LatencyComponent.MODEL,
                    severity="high",
                    message=(
                        f"Model {row.model_id} throttle rate is {row.throttle_rate:.2%} "
                        f"(threshold {settings.high_throttle_rate_threshold:.2%}); "
                        "throttling can inflate end-to-end latency."
                    ),
                    latency_ms=row.latency_p95_ms,
                    evidence={
                        "grain_key": row.grain_key,
                        "throttles": row.throttles,
                        "invocations": row.invocations,
                        "quota_utilization": row.quota_utilization,
                    },
                )
            )
        if row.error_rate is not None and row.error_rate >= settings.high_error_rate_threshold:
            findings.append(
                LatencyBottleneckFinding(
                    finding_id=str(uuid.uuid4()),
                    scope="model",
                    subject=row.model_id,
                    component=LatencyComponent.MODEL,
                    severity="medium",
                    message=(
                        f"Model {row.model_id} error rate is {row.error_rate:.2%} "
                        f"(threshold {settings.high_error_rate_threshold:.2%})."
                    ),
                    evidence={
                        "grain_key": row.grain_key,
                        "client_errors": row.client_errors,
                        "server_errors": row.server_errors,
                        "invocations": row.invocations,
                    },
                )
            )
    return findings


def _application_metric_bottlenecks(
    rates: list[PerformanceRates],
    settings: LatencySettings,
) -> list[LatencyBottleneckFinding]:
    findings: list[LatencyBottleneckFinding] = []
    # Aggregate by application using available grain rows (do not average percentiles).
    by_app: dict[str, list[PerformanceRates]] = {}
    for row in rates:
        app = row.application or "unknown-app"
        by_app.setdefault(app, []).append(row)

    for app, rows in by_app.items():
        high_latency_models = [
            row
            for row in rows
            if row.latency_p95_ms is not None
            and row.latency_p95_ms >= settings.high_latency_p95_ms_threshold
        ]
        if not high_latency_models:
            continue
        # Report the worst model grain as evidence; do not invent an app-level percentile.
        worst = max(high_latency_models, key=lambda row: row.latency_p95_ms or 0.0)
        findings.append(
            LatencyBottleneckFinding(
                finding_id=str(uuid.uuid4()),
                scope="application",
                subject=app,
                component=LatencyComponent.END_TO_END,
                severity="high",
                message=(
                    f"Application {app} has {len(high_latency_models)} model grain(s) above "
                    f"P95 latency threshold; worst model={worst.model_id} "
                    f"at {worst.latency_p95_ms:.1f}ms."
                ),
                latency_ms=worst.latency_p95_ms,
                evidence={
                    "high_latency_grains": [
                        {
                            "model_id": row.model_id,
                            "latency_p95_ms": row.latency_p95_ms,
                            "grain_key": row.grain_key,
                        }
                        for row in high_latency_models
                    ],
                    "note": (
                        "application severity uses per-model window percentiles; "
                        "no cross-model percentile averaging was performed"
                    ),
                },
            )
        )
    return findings


def _span_component_bottlenecks(
    span_breakdowns: list[SpanLatencyBreakdown],
    settings: LatencySettings,
) -> list[LatencyBottleneckFinding]:
    findings: list[LatencyBottleneckFinding] = []
    for breakdown in span_breakdowns:
        if not breakdown.total_ms or breakdown.total_ms <= 0:
            continue
        components = [
            (LatencyComponent.MODEL, breakdown.model_ms),
            (LatencyComponent.RETRIEVAL, breakdown.retrieval_ms),
            (LatencyComponent.TOOL, breakdown.tool_ms),
            (LatencyComponent.ORCHESTRATION, breakdown.orchestration_ms),
            (LatencyComponent.APPLICATION, breakdown.application_ms),
        ]
        for component, value in components:
            if value is None:
                continue
            share = value / breakdown.total_ms
            if share < settings.bottleneck_share_threshold:
                continue
            scope = "application" if breakdown.application else "model"
            subject = breakdown.application or breakdown.model_id or breakdown.grain_key
            findings.append(
                LatencyBottleneckFinding(
                    finding_id=str(uuid.uuid4()),
                    scope=scope,
                    subject=subject,
                    component=component,
                    severity="high" if share >= 0.5 else "medium",
                    message=(
                        f"{component.value} spans account for {share:.0%} of observed latency "
                        f"({value:.1f}ms of {breakdown.total_ms:.1f}ms) for {subject}."
                    ),
                    latency_ms=value,
                    share_of_total=share,
                    evidence={
                        "grain_key": breakdown.grain_key,
                        "span_count": breakdown.span_count,
                        "breakdown": {
                            "model_ms": breakdown.model_ms,
                            "retrieval_ms": breakdown.retrieval_ms,
                            "tool_ms": breakdown.tool_ms,
                            "orchestration_ms": breakdown.orchestration_ms,
                            "application_ms": breakdown.application_ms,
                            "unknown_ms": breakdown.unknown_ms,
                        },
                    },
                )
            )
    return findings
