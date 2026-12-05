"""Latency / model-performance orchestration service."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from aws_ops_daemon.aws.guards import ensure_read_only
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.inventory.concurrency import run_bounded
from aws_ops_daemon.latency.api_catalog import validate_latency_api_catalog
from aws_ops_daemon.latency.bottlenecks import detect_latency_bottlenecks
from aws_ops_daemon.latency.correlations import build_latency_correlations
from aws_ops_daemon.latency.discovery import CloudWatchMetricDiscovery
from aws_ops_daemon.latency.models import (
    DiscoveredMetric,
    LatencySnapshot,
    MetricDatapoint,
    MetricSeriesSummary,
    TraceSpanRecord,
)
from aws_ops_daemon.latency.percentiles import refuse_averaged_global_percentile
from aws_ops_daemon.latency.query_controls import QueryBudget, resolve_collection_window
from aws_ops_daemon.latency.rates import build_performance_rates
from aws_ops_daemon.latency.repository import LatencyRepository
from aws_ops_daemon.latency.sources.cloudwatch import CloudWatchMetricsCollector
from aws_ops_daemon.latency.spans import XRaySpanSource, build_span_breakdowns
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.latency")


class LatencyAnalysisService:
    """Discover CloudWatch metrics, collect datapoints, and analyze performance."""

    def __init__(
        self,
        config: AppConfig,
        session_factory: AwsSessionFactory | None = None,
        repository: LatencyRepository | None = None,
    ) -> None:
        self._config = config
        self._session_factory = session_factory or AwsSessionFactory()
        self._repository = repository or LatencyRepository(config.storage.sqlite_path)

    def analyze(
        self,
        *,
        persist: bool = True,
        provided_spans: list[TraceSpanRecord] | None = None,
    ) -> LatencySnapshot:
        ensure_read_only(self._config)
        if not self._config.features.latency_analysis:
            return LatencySnapshot(
                snapshot_id=str(uuid.uuid4()),
                state=MissingDataState.MISSING,
                summary="latency_analysis feature flag is disabled",
            )
        validate_latency_api_catalog()
        self._repository.initialize()

        targets = [
            SessionTarget(account=account, region=region)
            for account in self._config.aws.accounts
            if account.enabled
            for region in account.regions
        ]
        if not targets:
            return LatencySnapshot(
                snapshot_id=str(uuid.uuid4()),
                state=MissingDataState.MISSING,
                summary="no enabled account/region targets",
            )

        # Resolve a shared outer window from management lookback; per-target
        # incremental watermarks may narrow the start further.
        lookback = self._config.aws.collection.default_lookback_hours
        base_start, base_end, _ = resolve_collection_window(
            self._config.latency,
            lookback_hours=lookback,
        )

        discovery = CloudWatchMetricDiscovery(self._config.latency, self._session_factory)
        collector = CloudWatchMetricsCollector(self._config.latency, self._session_factory)
        xray = XRaySpanSource(self._config.latency, self._session_factory)

        all_metrics: list[DiscoveredMetric] = []
        all_series: list[MetricSeriesSummary] = []
        all_datapoints: list[MetricDatapoint] = []
        all_spans: list[TraceSpanRecord] = list(provided_spans or [])
        errors: list[str] = []
        budgets: list[QueryBudget] = []

        def _collect_target(target: SessionTarget) -> dict[str, object]:
            watermark = self._repository.get_watermark(target.account.account_id, target.region)
            start, end, incremental = resolve_collection_window(
                self._config.latency,
                lookback_hours=lookback,
                now=base_end,
                watermark=watermark,
            )
            budget = QueryBudget(
                settings=self._config.latency,
                window_start=start,
                window_end=end,
                incremental=incremental,
            )
            result: dict[str, object] = {
                "target": target,
                "budget": budget,
                "metrics": [],
                "series": [],
                "datapoints": [],
                "spans": [],
                "error": None,
            }
            try:
                metrics = discovery.discover_for_target(target, budget)
                datapoints, series = collector.collect(target=target, metrics=metrics, budget=budget)
                spans = xray.collect(target=target, budget=budget)
                result.update(
                    {
                        "metrics": metrics,
                        "series": series,
                        "datapoints": datapoints,
                        "spans": spans,
                    }
                )
            except Exception as exc:
                LOGGER.exception(
                    "latency collection failed for %s/%s",
                    target.account.account_id,
                    target.region,
                )
                result["error"] = f"{target.account.account_id}/{target.region}:{type(exc).__name__}:{exc}"
            return result

        collected = run_bounded(
            targets,
            _collect_target,
            max_workers=min(
                self._config.aws.collection.max_parallel_accounts
                * self._config.aws.collection.max_parallel_regions,
                max(1, len(targets)),
            ),
        )

        for item in collected:
            budget = item["budget"]
            assert isinstance(budget, QueryBudget)
            budgets.append(budget)
            if item["error"]:
                errors.append(str(item["error"]))
            all_metrics.extend(item["metrics"])  # type: ignore[arg-type]
            all_series.extend(item["series"])  # type: ignore[arg-type]
            all_datapoints.extend(item["datapoints"])  # type: ignore[arg-type]
            all_spans.extend(item["spans"])  # type: ignore[arg-type]
            target = item["target"]
            assert isinstance(target, SessionTarget)
            if persist and item["error"] is None:
                self._repository.set_watermark(
                    target.account.account_id,
                    target.region,
                    budget.window_end,
                )

        window_start = min((b.window_start for b in budgets), default=base_start)
        window_end = max((b.window_end for b in budgets), default=base_end)

        rates = build_performance_rates(all_series, window_start=window_start, window_end=window_end)
        correlations = build_latency_correlations(rates, all_datapoints)
        span_breakdowns = build_span_breakdowns(all_spans)
        bottlenecks = detect_latency_bottlenecks(rates, span_breakdowns, self._config.latency)

        # Explicitly refuse a fake global percentile.
        series_p95 = [row.latency_p95_ms for row in rates if row.latency_p95_ms is not None]
        global_p95, global_p95_state, global_p95_note = refuse_averaged_global_percentile(
            [float(v) for v in series_p95]
        )

        merged_cost = _merge_budgets(budgets, window_start=window_start, window_end=window_end)
        if global_p95_note:
            merged_cost.notes.append(global_p95_note)

        metrics = {
            "discovered_metrics": float(len(all_metrics)),
            "series_count": float(len(all_series)),
            "rate_grains": float(len(rates)),
            "correlation_findings": float(len(correlations)),
            "span_breakdowns": float(len(span_breakdowns)),
            "bottleneck_findings": float(len(bottlenecks)),
            "metric_queries_issued": float(merged_cost.metric_queries_issued),
            "datapoints_returned": float(merged_cost.datapoints_returned),
            "high_latency_grains": float(
                sum(
                    1
                    for row in rates
                    if row.latency_p95_ms is not None
                    and row.latency_p95_ms >= self._config.latency.high_latency_p95_ms_threshold
                )
            ),
        }
        if global_p95 is not None:
            metrics["global_latency_p95_ms"] = global_p95
        metrics["global_latency_p95_available"] = 1.0 if global_p95_state == MissingDataState.AVAILABLE else 0.0

        state = _snapshot_state(all_series, errors, all_metrics)
        summary = (
            f"Latency snapshot with {len(all_metrics)} discovered metrics, "
            f"{len(rates)} performance grains, {len(bottlenecks)} bottlenecks. "
            f"Queries={merged_cost.metric_queries_issued}, datapoints={merged_cost.datapoints_returned}."
        )
        if errors:
            summary += f" Partial failures: {len(errors)}."
        if global_p95_state != MissingDataState.AVAILABLE:
            summary += " Global P95 withheld (never averaged from series percentiles)."

        snapshot = LatencySnapshot(
            snapshot_id=str(uuid.uuid4()),
            created_at=datetime.now(UTC),
            state=state,
            discovered_metrics=all_metrics,
            series=all_series,
            rates=rates,
            correlations=correlations,
            span_breakdowns=span_breakdowns,
            bottlenecks=bottlenecks,
            query_cost=merged_cost,
            metrics=metrics,
            summary=summary,
            errors=errors,
        )
        if persist:
            self._repository.save_snapshot(snapshot)
        return snapshot


def _merge_budgets(budgets: list[QueryBudget], *, window_start: datetime, window_end: datetime):
    from aws_ops_daemon.latency.models import QueryCostReport

    if not budgets:
        return QueryCostReport(
            window_start=window_start,
            window_end=window_end,
            incremental=False,
        )
    notes: list[str] = []
    namespaces: list[str] = []
    for budget in budgets:
        notes.extend(budget.notes)
        namespaces.extend(budget.namespaces_probed)
    return QueryCostReport(
        window_start=window_start,
        window_end=window_end,
        incremental=any(b.incremental for b in budgets),
        namespaces_probed=sorted(set(namespaces)),
        metrics_discovered=sum(b.metrics_discovered for b in budgets),
        metric_queries_issued=sum(b.metric_queries_issued for b in budgets),
        metric_queries_skipped_budget=sum(b.metric_queries_skipped_budget for b in budgets),
        datapoints_returned=sum(b.datapoints_returned for b in budgets),
        datapoints_truncated=any(b.datapoints_truncated for b in budgets),
        list_metrics_calls=sum(b.list_metrics_calls for b in budgets),
        get_metric_data_calls=sum(b.get_metric_data_calls for b in budgets),
        xray_calls=sum(b.xray_calls for b in budgets),
        notes=list(dict.fromkeys(notes)),
    )


def _snapshot_state(
    series: list[MetricSeriesSummary],
    errors: list[str],
    metrics: list[DiscoveredMetric],
) -> MissingDataState:
    if series and not errors:
        return MissingDataState.AVAILABLE
    if series and errors:
        return MissingDataState.PARTIAL
    if metrics and errors:
        return MissingDataState.PARTIAL
    if errors:
        return MissingDataState.ERROR
    if metrics:
        return MissingDataState.PARTIAL
    return MissingDataState.MISSING
