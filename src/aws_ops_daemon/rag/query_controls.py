"""Bounded query windows and budgets for RAG passive telemetry collection."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from aws_ops_daemon.config.models import RagSettings


@dataclass
class RagQueryBudget:
    settings: RagSettings
    window_start: datetime
    window_end: datetime
    incremental: bool
    metric_queries_issued: int = 0
    metric_queries_skipped: int = 0
    log_events_accepted: int = 0
    log_events_truncated: bool = False
    xray_calls: int = 0
    notes: list[str] = field(default_factory=list)

    def can_issue_metric_queries(self, count: int = 1) -> bool:
        return (self.metric_queries_issued + count) <= self.settings.max_metric_queries_per_run

    def record_metric_queries(self, count: int) -> None:
        self.metric_queries_issued += count

    def skip_metric_queries(self, count: int, reason: str) -> None:
        self.metric_queries_skipped += count
        if reason not in self.notes:
            self.notes.append(reason)

    def accept_log_events(self, count: int) -> int:
        remaining = self.settings.max_log_events_per_run - self.log_events_accepted
        if remaining <= 0:
            self.log_events_truncated = True
            return 0
        accepted = min(remaining, count)
        self.log_events_accepted += accepted
        if accepted < count:
            self.log_events_truncated = True
            self.notes.append("log event budget exhausted; remaining events truncated")
        return accepted


def resolve_rag_window(
    settings: RagSettings,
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
