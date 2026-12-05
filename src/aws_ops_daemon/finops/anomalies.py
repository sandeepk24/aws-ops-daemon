"""Detect Bedrock spending anomalies and waste signals."""

from __future__ import annotations

import uuid
from collections import defaultdict

from aws_ops_daemon.config.models import FinOpsSettings
from aws_ops_daemon.finops.models import (
    AggregationPeriod,
    CostAnomaly,
    CostBasis,
    CostCategory,
    CostLineItem,
)


def detect_cost_anomalies(
    line_items: list[CostLineItem],
    settings: FinOpsSettings,
    *,
    provisioned_utilization: dict[str, float] | None = None,
) -> list[CostAnomaly]:
    anomalies: list[CostAnomaly] = []
    anomalies.extend(_growth_anomalies(line_items, settings))
    anomalies.extend(_expensive_model_anomalies(line_items, settings))
    anomalies.extend(_idle_provisioned(provisioned_utilization or {}, settings))
    return anomalies


def _growth_anomalies(items: list[CostLineItem], settings: FinOpsSettings) -> list[CostAnomaly]:
    daily = [
        item
        for item in items
        if item.period == AggregationPeriod.DAILY and item.basis in {CostBasis.ACTUAL, CostBasis.ALLOCATED}
    ]
    by_day: dict = defaultdict(float)
    for item in daily:
        by_day[item.period_start] += item.amount_usd
    if len(by_day) < 4:
        return []
    days = sorted(by_day)
    anomalies: list[CostAnomaly] = []
    window = days[-7:] if len(days) >= 7 else days
    prior = days[-(len(window) * 2) : -len(window)] if len(days) >= len(window) * 2 else []
    if not prior:
        return []
    recent_avg = sum(by_day[d] for d in window) / len(window)
    prior_avg = sum(by_day[d] for d in prior) / len(prior)
    if prior_avg <= 0:
        return []
    growth_pct = (recent_avg - prior_avg) / prior_avg * 100.0
    if growth_pct >= settings.anomaly_growth_pct_threshold:
        anomalies.append(
            CostAnomaly(
                anomaly_id=str(uuid.uuid4()),
                anomaly_type="cost_growth",
                severity="HIGH" if growth_pct >= settings.anomaly_growth_pct_threshold * 2 else "MEDIUM",
                message=(
                    f"Bedrock spend grew {growth_pct:.1f}% versus the prior window "
                    f"(threshold {settings.anomaly_growth_pct_threshold:.1f}%)."
                ),
                amount_usd=recent_avg - prior_avg,
                metadata={"growth_pct": growth_pct, "recent_avg": recent_avg, "prior_avg": prior_avg},
            )
        )
    # Spike: single day > 2x median of recent window.
    values = sorted(by_day[d] for d in window)
    median = values[len(values) // 2]
    last_day = days[-1]
    if median > 0 and by_day[last_day] >= median * 2:
        anomalies.append(
            CostAnomaly(
                anomaly_id=str(uuid.uuid4()),
                anomaly_type="spend_spike",
                severity="HIGH",
                message=f"Spend spike on {last_day.isoformat()}: ${by_day[last_day]:.2f} vs median ${median:.2f}.",
                amount_usd=by_day[last_day],
                metadata={"day": last_day.isoformat(), "median": median},
            )
        )
    return anomalies


def _expensive_model_anomalies(items: list[CostLineItem], settings: FinOpsSettings) -> list[CostAnomaly]:
    by_model: dict[str, float] = defaultdict(float)
    for item in items:
        if item.basis not in {CostBasis.ACTUAL, CostBasis.ALLOCATED}:
            continue
        if item.category not in {CostCategory.INFERENCE, CostCategory.EMBEDDING, CostCategory.RERANKING}:
            continue
        if not item.model:
            continue
        by_model[item.model] += item.amount_usd
    total = sum(by_model.values())
    if total <= 0:
        return []
    anomalies: list[CostAnomaly] = []
    for model, amount in sorted(by_model.items(), key=lambda kv: kv[1], reverse=True):
        share = amount / total * 100.0
        if share >= settings.expensive_model_share_pct_threshold:
            anomalies.append(
                CostAnomaly(
                    anomaly_id=str(uuid.uuid4()),
                    anomaly_type="expensive_model",
                    severity="MEDIUM",
                    message=f"Model {model} accounts for {share:.1f}% of attributed model spend (${amount:.2f}).",
                    amount_usd=amount,
                    metadata={"model": model, "share_pct": share},
                )
            )
    return anomalies


def _idle_provisioned(utilization: dict[str, float], settings: FinOpsSettings) -> list[CostAnomaly]:
    anomalies: list[CostAnomaly] = []
    for provisioned_arn, util in utilization.items():
        if util < settings.idle_provisioned_utilization_threshold:
            anomalies.append(
                CostAnomaly(
                    anomaly_id=str(uuid.uuid4()),
                    anomaly_type="idle_provisioned_capacity",
                    severity="HIGH",
                    message=(
                        f"Provisioned throughput {provisioned_arn} utilization {util:.1%} "
                        f"is below threshold {settings.idle_provisioned_utilization_threshold:.1%}."
                    ),
                    metadata={"provisioned_arn": provisioned_arn, "utilization": util},
                )
            )
    return anomalies
