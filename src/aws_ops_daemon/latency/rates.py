"""Throughput, error-rate, throttle-rate, and tokens/sec analytics."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from aws_ops_daemon.latency.models import (
    MetricNamespaceFamily,
    MetricSemantic,
    MetricSeriesSummary,
    PerformanceRates,
)
from aws_ops_daemon.latency.percentiles import window_percentiles_from_series
from aws_ops_daemon.schemas.common import MissingDataState


def build_performance_rates(
    series: list[MetricSeriesSummary],
    *,
    window_start: datetime,
    window_end: datetime,
) -> list[PerformanceRates]:
    """Aggregate discovered series into per-grain performance rates.

    Latency percentiles are copied only from window-scoped CloudWatch queries for
    that grain. Global percentiles are never synthesized by averaging grains.
    """
    duration_s = max(1.0, (window_end - window_start).total_seconds())
    grouped: dict[str, list[MetricSeriesSummary]] = defaultdict(list)
    for item in series:
        grouped[_grain_key(item)].append(item)

    results: list[PerformanceRates] = []
    for grain_key, items in grouped.items():
        by_semantic: dict[MetricSemantic, list[MetricSeriesSummary]] = defaultdict(list)
        for item in items:
            by_semantic[item.metric.semantic].append(item)

        first = items[0]
        model_id = _dim(first, "ModelId") or _dim(first, "modelId")
        application = _dim(first, "Application") or _dim(first, "application")
        invocations = _sum_semantic(by_semantic, MetricSemantic.INVOCATIONS)
        client_errors = _sum_semantic(by_semantic, MetricSemantic.CLIENT_ERRORS)
        server_errors = _sum_semantic(by_semantic, MetricSemantic.SERVER_ERRORS)
        throttles = _sum_semantic(by_semantic, MetricSemantic.THROTTLES)
        input_tokens = _sum_semantic(by_semantic, MetricSemantic.INPUT_TOKENS)
        output_tokens = _sum_semantic(by_semantic, MetricSemantic.OUTPUT_TOKENS)
        cache_read = _sum_semantic(by_semantic, MetricSemantic.CACHE_READ_TOKENS)
        cache_write = _sum_semantic(by_semantic, MetricSemantic.CACHE_WRITE_TOKENS)
        quota = _avg_semantic(by_semantic, MetricSemantic.QUOTA_UTILIZATION)

        latency_series = by_semantic.get(MetricSemantic.INVOCATION_LATENCY) or []
        ttft_series = by_semantic.get(MetricSemantic.TIME_TO_FIRST_TOKEN) or []
        lat_p50 = lat_p95 = lat_p99 = None
        ttft_p50 = ttft_p95 = ttft_p99 = None
        evidence: dict[str, object] = {"series_count": len(items)}

        if len(latency_series) == 1:
            lat_p50, lat_p95, lat_p99, lat_state, lat_note = window_percentiles_from_series(
                latency_series[0]
            )
            evidence["latency_percentile_state"] = lat_state.value
            if lat_note:
                evidence["latency_percentile_note"] = lat_note
        elif len(latency_series) > 1:
            evidence["latency_percentile_state"] = MissingDataState.MISSING.value
            evidence["latency_percentile_note"] = (
                "multiple latency series in grain; refusing to average percentiles"
            )

        if len(ttft_series) == 1:
            ttft_p50, ttft_p95, ttft_p99, ttft_state, ttft_note = window_percentiles_from_series(
                ttft_series[0]
            )
            evidence["ttft_percentile_state"] = ttft_state.value
            if ttft_note:
                evidence["ttft_percentile_note"] = ttft_note

        error_rate = None
        throttle_rate = None
        if invocations is not None and invocations > 0:
            errors = (client_errors or 0.0) + (server_errors or 0.0)
            error_rate = errors / invocations
            throttle_rate = (throttles or 0.0) / invocations

        tokens_per_sec, tokens_status, tokens_note = _output_tokens_per_second(
            output_tokens=output_tokens,
            latency_series=latency_series,
            invocations=invocations,
            duration_s=duration_s,
        )
        if tokens_note:
            evidence["output_tokens_per_second_note"] = tokens_note

        results.append(
            PerformanceRates(
                grain_key=grain_key,
                account_id=first.metric.account_id,
                region=first.metric.region,
                model_id=model_id,
                application=application,
                namespace_family=first.metric.namespace_family
                if isinstance(first.metric.namespace_family, MetricNamespaceFamily)
                else MetricNamespaceFamily.UNKNOWN,
                invocations=invocations,
                throughput_per_second=(invocations / duration_s) if invocations is not None else None,
                error_rate=error_rate,
                throttle_rate=throttle_rate,
                client_errors=client_errors,
                server_errors=server_errors,
                throttles=throttles,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_read_tokens=cache_read,
                cache_write_tokens=cache_write,
                quota_utilization=quota,
                latency_p50_ms=lat_p50,
                latency_p95_ms=lat_p95,
                latency_p99_ms=lat_p99,
                ttft_p50_ms=ttft_p50,
                ttft_p95_ms=ttft_p95,
                ttft_p99_ms=ttft_p99,
                output_tokens_per_second=tokens_per_sec,
                output_tokens_per_second_status=tokens_status,
                status=MissingDataState.AVAILABLE if invocations is not None or lat_p95 is not None else MissingDataState.PARTIAL,
                evidence=evidence,
            )
        )
    return results


def _output_tokens_per_second(
    *,
    output_tokens: float | None,
    latency_series: list[MetricSeriesSummary],
    invocations: float | None,
    duration_s: float,
) -> tuple[float | None, MissingDataState, str | None]:
    """Compute output tokens/sec when compatible telemetry exists.

    Preferred: output_tokens / (mean_latency_seconds * invocations)
    when average latency and invocation counts are present.
    Fallback: output_tokens / window_seconds (throughput-style, marked PARTIAL).
    """
    if output_tokens is None:
        return None, MissingDataState.MISSING, "output token metric not discovered"

    if latency_series and invocations and invocations > 0:
        # Prefer Average statistic when present; else approximate from window p50.
        avg_ms = latency_series[0].average_value
        if avg_ms is None and latency_series[0].p50 is not None:
            avg_ms = latency_series[0].p50
        if avg_ms is not None and avg_ms > 0:
            total_gen_seconds = (avg_ms / 1000.0) * invocations
            if total_gen_seconds > 0:
                return (
                    output_tokens / total_gen_seconds,
                    MissingDataState.AVAILABLE,
                    "output_tokens / (avg_latency_s * invocations)",
                )

    if duration_s > 0 and output_tokens >= 0:
        return (
            output_tokens / duration_s,
            MissingDataState.PARTIAL,
            "fallback: output_tokens / wall_clock_window_seconds (generation-time unavailable)",
        )
    return None, MissingDataState.MISSING, "insufficient telemetry for tokens/sec"


def _grain_key(series: MetricSeriesSummary) -> str:
    metric = series.metric
    model = metric.dimensions.get("ModelId") or metric.dimensions.get("modelId") or "unknown-model"
    app = metric.dimensions.get("Application") or metric.dimensions.get("application") or "unknown-app"
    kb = metric.dimensions.get("KnowledgeBaseId") or ""
    return (
        f"{metric.account_id}|{metric.region}|{metric.namespace_family.value}|"
        f"{model}|{app}|{kb}"
    )


def _dim(series: MetricSeriesSummary, name: str) -> str | None:
    return series.metric.dimensions.get(name)


def _sum_semantic(
    by_semantic: dict[MetricSemantic, list[MetricSeriesSummary]],
    semantic: MetricSemantic,
) -> float | None:
    items = by_semantic.get(semantic) or []
    if not items:
        return None
    total = 0.0
    found = False
    for item in items:
        if item.sum_value is not None:
            total += item.sum_value
            found = True
    return total if found else None


def _avg_semantic(
    by_semantic: dict[MetricSemantic, list[MetricSeriesSummary]],
    semantic: MetricSemantic,
) -> float | None:
    items = by_semantic.get(semantic) or []
    values = [item.average_value for item in items if item.average_value is not None]
    if not values:
        values = [item.maximum_value for item in items if item.maximum_value is not None]
    if not values:
        return None
    return sum(values) / len(values)
