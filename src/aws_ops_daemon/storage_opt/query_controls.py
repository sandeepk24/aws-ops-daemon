"""Bounded windows and budgets for storage optimization collection."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from aws_ops_daemon.config.models import StorageOptimizationSettings


@dataclass
class StorageQueryBudget:
    settings: StorageOptimizationSettings
    window_start: datetime
    window_end: datetime
    incremental: bool
    metric_queries_issued: int = 0
    inventory_reports_read: int = 0
    list_objects_sampled: int = 0
    multipart_listed: int = 0
    source_documents_downloaded: int = 0
    notes: list[str] = field(default_factory=list)

    def can_issue_metric_queries(self, count: int = 1) -> bool:
        return (self.metric_queries_issued + count) <= self.settings.max_metric_queries_per_run

    def record_metric_queries(self, count: int) -> None:
        self.metric_queries_issued += count

    def can_read_inventory_report(self) -> bool:
        return self.inventory_reports_read < self.settings.max_inventory_report_objects

    def record_inventory_report(self) -> None:
        self.inventory_reports_read += 1


def resolve_storage_window(
    settings: StorageOptimizationSettings,
    *,
    lookback_hours: int,
    now: datetime | None = None,
    watermark: datetime | None = None,
) -> tuple[datetime, datetime, bool]:
    end = now or datetime.now(UTC)
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
    max_delta = timedelta(hours=settings.max_query_window_hours)
    default_start = end - timedelta(hours=min(lookback_hours, settings.max_query_window_hours))
    incremental = False
    if settings.incremental and watermark is not None:
        wm = watermark if watermark.tzinfo else watermark.replace(tzinfo=UTC)
        start = wm - timedelta(minutes=5)
        incremental = True
        if start < end - max_delta:
            start = end - max_delta
            incremental = False
        if start >= end:
            start = default_start
            incremental = False
    else:
        start = default_start
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    return start, end, incremental
