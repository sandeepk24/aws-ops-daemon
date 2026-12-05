"""Bounded windows and budgets for AgentOps collection."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from aws_ops_daemon.config.models import AgentOpsSettings


@dataclass
class AgentOpsQueryBudget:
    settings: AgentOpsSettings
    window_start: datetime
    window_end: datetime
    incremental: bool
    traces_fetched: int = 0
    log_events_accepted: int = 0
    insights_fetched: int = 0
    notes: list[str] = field(default_factory=list)

    def can_fetch_trace(self) -> bool:
        return self.traces_fetched < self.settings.max_traces_per_run

    def record_trace(self) -> None:
        self.traces_fetched += 1

    def accept_log_events(self, count: int) -> int:
        remaining = self.settings.max_log_events_per_run - self.log_events_accepted
        if remaining <= 0:
            return 0
        accepted = min(remaining, count)
        self.log_events_accepted += accepted
        if accepted < count:
            self.notes.append("log event budget exhausted")
        return accepted

    def can_fetch_insight(self) -> bool:
        return self.insights_fetched < self.settings.max_insights_per_run

    def record_insight(self) -> None:
        self.insights_fetched += 1


def resolve_agentops_window(
    settings: AgentOpsSettings,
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
