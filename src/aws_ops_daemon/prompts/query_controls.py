"""Bounded windows and collection budgets for invocation-log ingestion."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from aws_ops_daemon.config.models import PromptAnalyticsSettings


@dataclass
class PromptQueryBudget:
    settings: PromptAnalyticsSettings
    window_start: datetime
    window_end: datetime
    incremental: bool
    events_accepted: int = 0
    events_truncated: bool = False
    s3_objects_accepted: int = 0
    s3_objects_truncated: bool = False
    denied_s3_destinations: int = 0
    sources_configured: int = 0
    sources_missing_logs: int = 0
    filter_log_calls: int = 0
    s3_list_calls: int = 0
    s3_get_calls: int = 0
    notes: list[str] = field(default_factory=list)

    def accept_event(self) -> bool:
        if self.events_accepted >= self.settings.max_log_events_per_run:
            self.events_truncated = True
            return False
        self.events_accepted += 1
        return True

    def accept_s3_object(self) -> bool:
        if self.s3_objects_accepted >= self.settings.max_s3_objects_per_run:
            self.s3_objects_truncated = True
            return False
        self.s3_objects_accepted += 1
        return True


def resolve_prompt_window(
    settings: PromptAnalyticsSettings,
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
        if start >= end:
            start = default_start
            incremental = False
    else:
        start = default_start
    if end - start > max_delta:
        start = end - max_delta
    return start, end, incremental
