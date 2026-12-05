"""Correlate latency with prompt size, output size, model, time, and throttling."""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from datetime import datetime

from aws_ops_daemon.latency.models import (
    CorrelationFinding,
    MetricDatapoint,
    MetricSemantic,
    PerformanceRates,
)
from aws_ops_daemon.schemas.common import MissingDataState


def build_latency_correlations(
    rates: list[PerformanceRates],
    datapoints: list[MetricDatapoint] | None = None,
) -> list[CorrelationFinding]:
    """Produce correlation findings from grain-level rates and optional timeseries."""
    findings: list[CorrelationFinding] = []

    findings.extend(_correlate_rates(rates, driver="prompt_size", x_attr="input_tokens", y_attr="latency_p95_ms"))
    findings.extend(_correlate_rates(rates, driver="output_size", x_attr="output_tokens", y_attr="latency_p95_ms"))
    findings.extend(_correlate_rates(rates, driver="throttling", x_attr="throttle_rate", y_attr="latency_p95_ms"))
    findings.extend(_model_choice_latency(rates))
    if datapoints:
        findings.extend(_time_window_latency(datapoints))
    return findings


def _correlate_rates(
    rates: list[PerformanceRates],
    *,
    driver: str,
    x_attr: str,
    y_attr: str,
) -> list[CorrelationFinding]:
    pairs: list[tuple[float, float]] = []
    for row in rates:
        x = getattr(row, x_attr, None)
        y = getattr(row, y_attr, None)
        if x is None or y is None:
            continue
        pairs.append((float(x), float(y)))

    if len(pairs) < 3:
        return [
            CorrelationFinding(
                finding_id=str(uuid.uuid4()),
                driver=driver,
                method="pearson",
                coefficient=None,
                sample_size=len(pairs),
                interpretation=f"insufficient grain samples to correlate {driver} with latency",
                status=MissingDataState.MISSING,
                evidence={"required_samples": 3},
            )
        ]

    coefficient = _pearson([p[0] for p in pairs], [p[1] for p in pairs])
    interpretation = _interpret(driver, coefficient)
    return [
        CorrelationFinding(
            finding_id=str(uuid.uuid4()),
            driver=driver,
            method="pearson",
            coefficient=coefficient,
            sample_size=len(pairs),
            interpretation=interpretation,
            status=MissingDataState.AVAILABLE if coefficient is not None else MissingDataState.PARTIAL,
            evidence={"x": x_attr, "y": y_attr},
        )
    ]


def _model_choice_latency(rates: list[PerformanceRates]) -> list[CorrelationFinding]:
    by_model: dict[str, list[float]] = defaultdict(list)
    for row in rates:
        if row.model_id and row.latency_p95_ms is not None:
            by_model[row.model_id].append(row.latency_p95_ms)
    if len(by_model) < 2:
        return [
            CorrelationFinding(
                finding_id=str(uuid.uuid4()),
                driver="model_choice",
                method="group_mean_p95",
                coefficient=None,
                sample_size=len(by_model),
                interpretation="need at least two models with window P95 latency to compare choice effects",
                status=MissingDataState.MISSING,
                evidence={},
            )
        ]

    means = {model: sum(values) / len(values) for model, values in by_model.items()}
    ranked = sorted(means.items(), key=lambda item: item[1], reverse=True)
    spread = ranked[0][1] - ranked[-1][1]
    return [
        CorrelationFinding(
            finding_id=str(uuid.uuid4()),
            driver="model_choice",
            method="group_mean_p95",
            coefficient=spread,
            sample_size=sum(len(v) for v in by_model.values()),
            interpretation=(
                f"P95 latency spread across models is {spread:.1f}ms; "
                f"highest={ranked[0][0]} ({ranked[0][1]:.1f}ms), "
                f"lowest={ranked[-1][0]} ({ranked[-1][1]:.1f}ms)"
            ),
            status=MissingDataState.AVAILABLE,
            evidence={"model_mean_p95_ms": means},
        )
    ]


def _time_window_latency(datapoints: list[MetricDatapoint]) -> list[CorrelationFinding]:
    """Correlate hour-of-day with invocation latency averages (not percentiles)."""
    buckets: dict[int, list[float]] = defaultdict(list)
    for point in datapoints:
        if point.metric.semantic != MetricSemantic.INVOCATION_LATENCY:
            continue
        if point.statistic != "Average":
            continue
        hour = point.timestamp.hour if isinstance(point.timestamp, datetime) else None
        if hour is None:
            continue
        buckets[hour].append(point.value)
    if len(buckets) < 3:
        return [
            CorrelationFinding(
                finding_id=str(uuid.uuid4()),
                driver="time_window",
                method="hour_of_day_mean_latency",
                coefficient=None,
                sample_size=len(buckets),
                interpretation="insufficient hourly latency averages for time-window correlation",
                status=MissingDataState.MISSING,
                evidence={},
            )
        ]

    hours = sorted(buckets)
    means = [sum(buckets[h]) / len(buckets[h]) for h in hours]
    # Correlate hour index with mean latency as a coarse diurnal signal.
    coefficient = _pearson([float(h) for h in hours], means)
    peak_hour = max(hours, key=lambda h: sum(buckets[h]) / len(buckets[h]))
    return [
        CorrelationFinding(
            finding_id=str(uuid.uuid4()),
            driver="time_window",
            method="hour_of_day_mean_latency",
            coefficient=coefficient,
            sample_size=sum(len(v) for v in buckets.values()),
            interpretation=(
                f"hour-of-day vs mean latency pearson={coefficient}; "
                f"peak mean latency hour={peak_hour:02d}:00 UTC"
            ),
            status=MissingDataState.AVAILABLE if coefficient is not None else MissingDataState.PARTIAL,
            evidence={"hourly_mean_latency_ms": {str(h): sum(buckets[h]) / len(buckets[h]) for h in hours}},
        )
    ]


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n != len(ys) or n < 3:
        return None
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    den_x = math.sqrt(sum((x - mean_x) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - mean_y) ** 2 for y in ys))
    if den_x == 0 or den_y == 0:
        return None
    return num / (den_x * den_y)


def _interpret(driver: str, coefficient: float | None) -> str:
    if coefficient is None:
        return f"no defined correlation between {driver} and latency"
    strength = "weak"
    abs_c = abs(coefficient)
    if abs_c >= 0.7:
        strength = "strong"
    elif abs_c >= 0.4:
        strength = "moderate"
    direction = "positive" if coefficient >= 0 else "negative"
    return f"{strength} {direction} correlation ({coefficient:.3f}) between {driver} and P95 latency"
