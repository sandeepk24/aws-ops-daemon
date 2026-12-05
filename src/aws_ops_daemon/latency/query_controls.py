"""Bounded CloudWatch query windows, incremental refresh, and cost controls."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from aws_ops_daemon.config.models import LatencySettings
from aws_ops_daemon.latency.models import QueryCostReport


@dataclass
class QueryBudget:
    """Mutable accounting for one collection run."""

    settings: LatencySettings
    window_start: datetime
    window_end: datetime
    incremental: bool
    namespaces_probed: list[str] = field(default_factory=list)
    metrics_discovered: int = 0
    metric_queries_issued: int = 0
    metric_queries_skipped_budget: int = 0
    datapoints_returned: int = 0
    datapoints_truncated: bool = False
    list_metrics_calls: int = 0
    get_metric_data_calls: int = 0
    xray_calls: int = 0
    notes: list[str] = field(default_factory=list)

    def can_issue_queries(self, count: int = 1) -> bool:
        return (self.metric_queries_issued + count) <= self.settings.max_metric_queries_per_run

    def record_queries(self, count: int) -> None:
        self.metric_queries_issued += count

    def skip_queries(self, count: int, reason: str) -> None:
        self.metric_queries_skipped_budget += count
        if reason not in self.notes:
            self.notes.append(reason)

    def can_accept_datapoints(self, count: int) -> bool:
        return (self.datapoints_returned + count) <= self.settings.max_datapoints_per_run

    def record_datapoints(self, count: int) -> int:
        """Record datapoints and return how many were accepted under the cap."""
        remaining = self.settings.max_datapoints_per_run - self.datapoints_returned
        if remaining <= 0:
            self.datapoints_truncated = True
            return 0
        accepted = min(remaining, count)
        self.datapoints_returned += accepted
        if accepted < count:
            self.datapoints_truncated = True
            self.notes.append("datapoint budget exhausted; remaining points truncated")
        return accepted

    def to_report(self) -> QueryCostReport:
        return QueryCostReport(
            window_start=self.window_start,
            window_end=self.window_end,
            incremental=self.incremental,
            namespaces_probed=list(self.namespaces_probed),
            metrics_discovered=self.metrics_discovered,
            metric_queries_issued=self.metric_queries_issued,
            metric_queries_skipped_budget=self.metric_queries_skipped_budget,
            datapoints_returned=self.datapoints_returned,
            datapoints_truncated=self.datapoints_truncated,
            list_metrics_calls=self.list_metrics_calls,
            get_metric_data_calls=self.get_metric_data_calls,
            xray_calls=self.xray_calls,
            notes=list(self.notes),
        )


def resolve_collection_window(
    settings: LatencySettings,
    *,
    lookback_hours: int,
    now: datetime | None = None,
    watermark: datetime | None = None,
) -> tuple[datetime, datetime, bool]:
    """Resolve a bounded collection window, optionally starting from a watermark.

    Returns ``(start, end, incremental_applied)``.
    """
    end = now or datetime.now(UTC)
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)

    max_delta = timedelta(hours=settings.max_query_window_hours)
    default_start = end - timedelta(hours=min(lookback_hours, settings.max_query_window_hours))

    incremental = False
    if settings.incremental and watermark is not None:
        wm = watermark if watermark.tzinfo else watermark.replace(tzinfo=UTC)
        # Overlap slightly so boundary datapoints are not lost.
        start = wm - timedelta(minutes=5)
        incremental = True
        if start < end - max_delta:
            start = end - max_delta
            notes_reason = "incremental watermark exceeded max_query_window_hours; clamped"
        else:
            notes_reason = None
        if start >= end:
            start = default_start
            incremental = False
            notes_reason = "watermark at/after now; fell back to lookback window"
    else:
        start = default_start
        notes_reason = None

    if end - start > max_delta:
        start = end - max_delta

    # notes_reason is consumed by caller via budget.notes if needed
    _ = notes_reason
    return start, end, incremental


def estimated_datapoints_for_window(
    *,
    window_start: datetime,
    window_end: datetime,
    period_seconds: int,
    series_count: int,
    statistics_per_series: int,
) -> int:
    """Estimate datapoint volume before issuing GetMetricData."""
    seconds = max(0.0, (window_end - window_start).total_seconds())
    periods = max(1, int(seconds // max(period_seconds, 1)) + 1)
    return periods * max(series_count, 0) * max(statistics_per_series, 1)
