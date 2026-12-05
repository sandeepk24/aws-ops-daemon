"""CloudWatch GetMetricData collector with bounded query cost controls."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import LatencySettings
from aws_ops_daemon.latency.api_catalog import assert_latency_operation_allowed
from aws_ops_daemon.latency.models import (
    DiscoveredMetric,
    MetricDatapoint,
    MetricSeriesSummary,
)
from aws_ops_daemon.latency.query_controls import QueryBudget, estimated_datapoints_for_window
from aws_ops_daemon.latency.semantics import is_latency_metric
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.latency.cloudwatch")


class CloudWatchMetricsCollector:
    """Collect datapoints and series summaries for discovered metrics only."""

    def __init__(
        self,
        settings: LatencySettings,
        session_factory: AwsSessionFactory,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def collect(
        self,
        *,
        target: SessionTarget,
        metrics: list[DiscoveredMetric],
        budget: QueryBudget,
    ) -> tuple[list[MetricDatapoint], list[MetricSeriesSummary]]:
        if not self._settings.cloudwatch_enabled or not metrics:
            return [], []
        assert_latency_operation_allowed("cloudwatch", "GetMetricData")

        # Prioritize latency and error/throttle/token metrics for limited budgets.
        ordered = sorted(metrics, key=_priority_score)
        queries = self._build_queries(ordered, budget)
        if not queries:
            return [], []

        session = self._session_factory.create_target_session(target)
        client = session.client("cloudwatch", region_name=target.region)

        datapoints: list[MetricDatapoint] = []
        series_map: dict[str, MetricSeriesSummary] = {}
        query_index = {q["Id"]: q for q in queries}

        batch_size = self._settings.get_metric_data_batch_size
        for offset in range(0, len(queries), batch_size):
            batch = queries[offset : offset + batch_size]
            if not budget.can_issue_queries(len(batch)):
                budget.skip_queries(len(batch), "metric query budget exhausted")
                break
            try:
                responses = self._get_metric_data_pages(client, batch, budget)
            except Exception as exc:
                LOGGER.exception("GetMetricData failed for %s/%s", target.account.account_id, target.region)
                budget.notes.append(f"get_metric_data_failed:{type(exc).__name__}:{exc}")
                continue

            for result in responses:
                query_id = result.get("Id")
                meta = query_index.get(query_id or "")
                if meta is None:
                    continue
                metric: DiscoveredMetric = meta["_metric"]
                statistic: str = meta["_statistic"]
                percentile_scope: str | None = meta.get("_percentile_scope")
                timestamps = result.get("Timestamps") or []
                values = result.get("Values") or []
                pairs = list(zip(timestamps, values, strict=False))
                accepted = budget.record_datapoints(len(pairs))
                pairs = pairs[:accepted]

                # One summary row per metric identity (not per statistic).
                series_key = _series_key(metric)
                summary = series_map.get(series_key)
                if summary is None:
                    summary = MetricSeriesSummary(
                        metric=metric,
                        window_start=budget.window_start,
                        window_end=budget.window_end,
                        status=MissingDataState.AVAILABLE,
                    )
                    series_map[series_key] = summary

                for ts, value in pairs:
                    if isinstance(ts, datetime) and ts.tzinfo is None:
                        from datetime import UTC

                        ts = ts.replace(tzinfo=UTC)
                    datapoints.append(
                        MetricDatapoint(
                            metric=metric,
                            timestamp=ts if isinstance(ts, datetime) else budget.window_start,
                            statistic=statistic,
                            value=float(value),
                            unit=result.get("Unit"),
                        )
                    )
                    _accumulate_summary(
                        summary,
                        statistic,
                        float(value),
                        percentile_scope=percentile_scope,
                        period_count=len(pairs),
                    )

                if budget.datapoints_truncated:
                    budget.notes.append("stopped GetMetricData after datapoint budget")
                    break
            if budget.datapoints_truncated:
                break

        return datapoints, list(series_map.values())

    def _build_queries(
        self,
        metrics: list[DiscoveredMetric],
        budget: QueryBudget,
    ) -> list[dict[str, Any]]:
        stats = list(self._settings.statistics)
        extended = list(self._settings.extended_statistics)
        queries: list[dict[str, Any]] = []
        query_seq = 0

        # Pre-check estimated volume for the selected subset.
        stats_per = len(stats) + len(extended)
        estimate = estimated_datapoints_for_window(
            window_start=budget.window_start,
            window_end=budget.window_end,
            period_seconds=self._settings.period_seconds,
            series_count=min(len(metrics), self._settings.max_metric_queries_per_run // max(stats_per, 1)),
            statistics_per_series=stats_per,
        )
        if estimate > self._settings.max_datapoints_per_run:
            budget.notes.append(
                f"estimated datapoints {estimate} exceed budget "
                f"{self._settings.max_datapoints_per_run}; prioritizing high-value metrics"
            )

        window_period = _window_period_seconds(budget.window_start, budget.window_end)

        for metric in metrics:
            wanted_stats = list(stats)
            if metric.semantic.value in {"invocations", "throttles", "client_errors", "server_errors"}:
                wanted_stats = [s for s in stats if s in {"Sum", "SampleCount", "Average"}] or stats
            elif metric.semantic.value in {
                "input_tokens",
                "output_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
                "quota_utilization",
                "concurrent_invocations",
            }:
                wanted_stats = [s for s in stats if s in {"Sum", "Average", "Maximum", "SampleCount"}] or stats

            for statistic in wanted_stats:
                built = self._append_query(
                    queries=queries,
                    query_seq=query_seq,
                    metric=metric,
                    statistic=statistic,
                    period_seconds=self._settings.period_seconds,
                    budget=budget,
                    percentile_scope=None,
                )
                if built is None:
                    return queries
                queries, query_seq = built

            # Window-scoped percentile queries: one CloudWatch ExtendedStatistics
            # value over the full window. Never average per-period percentiles.
            if is_latency_metric(metric.semantic):
                for statistic in extended:
                    built = self._append_query(
                        queries=queries,
                        query_seq=query_seq,
                        metric=metric,
                        statistic=statistic,
                        period_seconds=window_period,
                        budget=budget,
                        percentile_scope="window",
                    )
                    if built is None:
                        return queries
                    queries, query_seq = built

            if len(queries) >= self._settings.max_metric_queries_per_run:
                budget.skip_queries(
                    max(0, len(metrics) * stats_per - len(queries)),
                    "metric query budget exhausted while building queries",
                )
                return queries
        return queries

    def _append_query(
        self,
        *,
        queries: list[dict[str, Any]],
        query_seq: int,
        metric: DiscoveredMetric,
        statistic: str,
        period_seconds: int,
        budget: QueryBudget,
        percentile_scope: str | None,
    ) -> tuple[list[dict[str, Any]], int] | None:
        if not budget.can_issue_queries(len(queries) + 1):
            budget.skip_queries(1, "metric query budget exhausted while building queries")
            return None
        if len(queries) >= self._settings.max_metric_queries_per_run:
            budget.skip_queries(1, "metric query budget exhausted while building queries")
            return None

        query_seq += 1
        query_id = f"m{query_seq}"
        metric_stat: dict[str, Any] = {
            "Metric": {
                "Namespace": metric.namespace,
                "MetricName": metric.metric_name,
                "Dimensions": [
                    {"Name": name, "Value": value}
                    for name, value in sorted(metric.dimensions.items())
                ],
            },
            "Period": max(60, period_seconds),
        }
        if _is_percentile_stat(statistic):
            metric_stat["ExtendedStatistics"] = [statistic]
            cloudwatch_stat_label = statistic
        else:
            metric_stat["Stat"] = statistic
            cloudwatch_stat_label = statistic

        queries.append(
            {
                "Id": query_id,
                "MetricStat": metric_stat,
                "ReturnData": True,
                "_metric": metric,
                "_statistic": cloudwatch_stat_label,
                "_percentile_scope": percentile_scope,
            }
        )
        return queries, query_seq

    def _get_metric_data_pages(
        self,
        client: Any,
        queries: list[dict[str, Any]],
        budget: QueryBudget,
    ) -> list[dict[str, Any]]:
        # Strip internal keys before the API call.
        api_queries = [
            {k: v for k, v in query.items() if not k.startswith("_")}
            for query in queries
        ]
        results: list[dict[str, Any]] = []
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {
                "MetricDataQueries": api_queries,
                "StartTime": budget.window_start,
                "EndTime": budget.window_end,
                "ScanBy": "TimestampAscending",
            }
            if token:
                kwargs["NextToken"] = token
            budget.get_metric_data_calls += 1
            budget.record_queries(len(api_queries) if token is None else 0)
            response = client.get_metric_data(**kwargs)
            results.extend(response.get("MetricDataResults") or [])
            token = response.get("NextToken")
            if not token:
                break
        return results


def _priority_score(metric: DiscoveredMetric) -> tuple[int, str]:
    priority = {
        "invocation_latency": 0,
        "time_to_first_token": 1,
        "retrieval_latency": 2,
        "invocations": 3,
        "throttles": 4,
        "client_errors": 5,
        "server_errors": 6,
        "input_tokens": 7,
        "output_tokens": 8,
        "cache_read_tokens": 9,
        "cache_write_tokens": 10,
        "quota_utilization": 11,
        "concurrent_invocations": 12,
        "other": 99,
    }.get(metric.semantic.value, 99)
    return (priority, metric.metric_name)


def _series_key(metric: DiscoveredMetric) -> str:
    dims = ",".join(f"{k}={v}" for k, v in sorted(metric.dimensions.items()))
    return f"{metric.account_id}|{metric.region}|{metric.namespace}|{metric.metric_name}|{dims}"


def _is_percentile_stat(statistic: str) -> bool:
    lowered = statistic.lower()
    return lowered.startswith("p") and lowered[1:].replace(".", "").isdigit()


def _window_period_seconds(window_start: datetime, window_end: datetime) -> int:
    seconds = int(max(60, (window_end - window_start).total_seconds()))
    # CloudWatch periods for extended statistics should be multiples of 60.
    return max(60, (seconds // 60) * 60)


def _accumulate_summary(
    summary: MetricSeriesSummary,
    statistic: str,
    value: float,
    *,
    percentile_scope: str | None,
    period_count: int,
) -> None:
    summary.datapoint_count += 1
    lowered = statistic.lower()
    if statistic == "Sum":
        summary.sum_value = (summary.sum_value or 0.0) + value
    elif statistic == "SampleCount":
        summary.sample_count = (summary.sample_count or 0.0) + value
    elif statistic == "Average":
        # Keep last-period average as a coarse signal; analytics prefers Sum/SampleCount.
        summary.average_value = value
    elif statistic == "Maximum":
        summary.maximum_value = value if summary.maximum_value is None else max(summary.maximum_value, value)
    elif _is_percentile_stat(statistic):
        if percentile_scope != "window":
            # Refuse to collapse per-period percentiles by averaging.
            if summary.notes is None:
                summary.notes = (
                    "per-period percentiles retained as datapoints only; "
                    "window percentile requires a single window-scoped query"
                )
            return
        if period_count > 1 and summary.percentile_source != "cloudwatch_window_extended_statistics":
            # Multiple values for a "window" query means the period was too small;
            # do not invent a global percentile by averaging them.
            summary.notes = (
                "window percentile query returned multiple periods; "
                "refusing to average percentiles"
            )
            if lowered == "p50":
                summary.p50 = None
            elif lowered == "p95":
                summary.p95 = None
            elif lowered == "p99":
                summary.p99 = None
            return
        if lowered == "p50":
            summary.p50 = value
        elif lowered == "p95":
            summary.p95 = value
        elif lowered == "p99":
            summary.p99 = value
        summary.percentile_source = "cloudwatch_window_extended_statistics"
