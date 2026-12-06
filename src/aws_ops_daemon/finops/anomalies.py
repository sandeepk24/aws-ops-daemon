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
    anomalies.extend(_growth_anomalies(line_items, settings, period=AggregationPeriod.DAILY, window_size=7))
    anomalies.extend(_growth_anomalies(line_items, settings, period=AggregationPeriod.WEEKLY, window_size=4))
    anomalies.extend(_growth_anomalies(line_items, settings, period=AggregationPeriod.MONTHLY, window_size=3))
    anomalies.extend(_expensive_model_anomalies(line_items, settings))
    anomalies.extend(_idle_provisioned(provisioned_utilization or {}, settings))
    return anomalies


def _growth_anomalies(
    items: list[CostLineItem],
    settings: FinOpsSettings,
    *,
    period: AggregationPeriod,
    window_size: int,
) -> list[CostAnomaly]:
    series = [
        item
        for item in items
        if item.period == period and item.basis in {CostBasis.ACTUAL, CostBasis.ALLOCATED}
    ]
    by_bucket: dict = defaultdict(float)
    for item in series:
        by_bucket[item.period_start] += item.amount_usd
    min_points = max(4, window_size)
    if len(by_bucket) < min_points:
        return []
    buckets = sorted(by_bucket)
    anomalies: list[CostAnomaly] = []
    window = buckets[-window_size:] if len(buckets) >= window_size else buckets
    prior = buckets[-(len(window) * 2) : -len(window)] if len(buckets) >= len(window) * 2 else []
    if not prior:
        return []
    recent_avg = sum(by_bucket[d] for d in window) / len(window)
    prior_avg = sum(by_bucket[d] for d in prior) / len(prior)
    if prior_avg <= 0:
        return []
    growth_pct = (recent_avg - prior_avg) / prior_avg * 100.0
    period_label = period.value.lower()
    if growth_pct >= settings.anomaly_growth_pct_threshold:
        anomalies.append(
            CostAnomaly(
                anomaly_id=str(uuid.uuid4()),
                anomaly_type=f"cost_growth_{period_label}",
                severity="HIGH" if growth_pct >= settings.anomaly_growth_pct_threshold * 2 else "MEDIUM",
                message=(
                    f"Bedrock {period_label} spend grew {growth_pct:.1f}% versus the prior window "
                    f"(threshold {settings.anomaly_growth_pct_threshold:.1f}%)."
                ),
                amount_usd=recent_avg - prior_avg,
                metadata={
                    "growth_pct": growth_pct,
                    "recent_avg": recent_avg,
                    "prior_avg": prior_avg,
                    "period": period.value,
                },
            )
        )
    values = sorted(by_bucket[d] for d in window)
    median = values[len(values) // 2]
    last_bucket = buckets[-1]
    if median > 0 and by_bucket[last_bucket] >= median * 2:
        anomalies.append(
            CostAnomaly(
                anomaly_id=str(uuid.uuid4()),
                anomaly_type=f"spend_spike_{period_label}",
                severity="HIGH",
                message=(
                    f"{period_label.title()} spend spike on {last_bucket.isoformat()}: "
                    f"${by_bucket[last_bucket]:.2f} vs median ${median:.2f}."
                ),
                amount_usd=by_bucket[last_bucket],
                metadata={"bucket": last_bucket.isoformat(), "median": median, "period": period.value},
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
