"""Percentile helpers that refuse invalid aggregation of percentiles."""

from __future__ import annotations

from aws_ops_daemon.latency.models import MetricSeriesSummary
from aws_ops_daemon.schemas.common import MissingDataState


def window_percentiles_from_series(
    series: MetricSeriesSummary,
) -> tuple[float | None, float | None, float | None, MissingDataState, str | None]:
    """Return P50/P95/P99 only when sourced from a single window-scoped query."""
    if series.percentile_source != "cloudwatch_window_extended_statistics":
        return (
            None,
            None,
            None,
            MissingDataState.MISSING,
            "window percentiles unavailable without a single CloudWatch ExtendedStatistics query",
        )
    if series.p50 is None and series.p95 is None and series.p99 is None:
        return None, None, None, MissingDataState.MISSING, "no percentile values returned"
    return series.p50, series.p95, series.p99, MissingDataState.AVAILABLE, series.percentile_source


def refuse_averaged_global_percentile(
    series_percentiles: list[float],
) -> tuple[float | None, MissingDataState, str]:
    """Explicitly refuse computing a global percentile by averaging series percentiles."""
    if not series_percentiles:
        return None, MissingDataState.MISSING, "no series percentiles available"
    return (
        None,
        MissingDataState.MISSING,
        (
            f"refused to average {len(series_percentiles)} series percentiles into a "
            "global percentile; query an undimensioned or raw-sample distribution instead"
        ),
    )
