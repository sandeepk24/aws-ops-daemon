from datetime import UTC, datetime, timedelta

from aws_ops_daemon.latency.models import (
    DiscoveredMetric,
    MetricNamespaceFamily,
    MetricSemantic,
    MetricSeriesSummary,
)
from aws_ops_daemon.latency.percentiles import refuse_averaged_global_percentile, window_percentiles_from_series
from aws_ops_daemon.latency.rates import build_performance_rates
from aws_ops_daemon.schemas.common import MissingDataState


def _metric(semantic: MetricSemantic, name: str, model: str = "m1") -> DiscoveredMetric:
    return DiscoveredMetric(
        namespace="AWS/Bedrock",
        namespace_family=MetricNamespaceFamily.BEDROCK,
        metric_name=name,
        semantic=semantic,
        dimensions={"ModelId": model, "Application": "app1"},
        account_id="111122223333",
        region="us-east-1",
    )


def test_refuse_averaged_global_percentile() -> None:
    value, state, note = refuse_averaged_global_percentile([10.0, 20.0, 30.0])
    assert value is None
    assert state == MissingDataState.MISSING
    assert "refused to average" in note


def test_window_percentiles_require_window_scoped_source() -> None:
    start = datetime.now(UTC) - timedelta(hours=1)
    end = datetime.now(UTC)
    series = MetricSeriesSummary(
        metric=_metric(MetricSemantic.INVOCATION_LATENCY, "InvocationLatency"),
        window_start=start,
        window_end=end,
        p95=123.0,
        percentile_source="averaged_periods",  # invalid
    )
    p50, p95, p99, state, _ = window_percentiles_from_series(series)
    assert p50 is None and p95 is None and p99 is None
    assert state == MissingDataState.MISSING


def test_performance_rates_compute_error_throttle_and_tokens_per_sec() -> None:
    start = datetime.now(UTC) - timedelta(hours=1)
    end = datetime.now(UTC)
    series = [
        MetricSeriesSummary(
            metric=_metric(MetricSemantic.INVOCATIONS, "Invocations"),
            window_start=start,
            window_end=end,
            sum_value=100.0,
        ),
        MetricSeriesSummary(
            metric=_metric(MetricSemantic.CLIENT_ERRORS, "InvocationClientErrors"),
            window_start=start,
            window_end=end,
            sum_value=5.0,
        ),
        MetricSeriesSummary(
            metric=_metric(MetricSemantic.THROTTLES, "InvocationThrottles"),
            window_start=start,
            window_end=end,
            sum_value=2.0,
        ),
        MetricSeriesSummary(
            metric=_metric(MetricSemantic.OUTPUT_TOKENS, "OutputTokenCount"),
            window_start=start,
            window_end=end,
            sum_value=50_000.0,
        ),
        MetricSeriesSummary(
            metric=_metric(MetricSemantic.INVOCATION_LATENCY, "InvocationLatency"),
            window_start=start,
            window_end=end,
            average_value=1000.0,
            p50=900.0,
            p95=1500.0,
            p99=2000.0,
            percentile_source="cloudwatch_window_extended_statistics",
        ),
    ]
    rates = build_performance_rates(series, window_start=start, window_end=end)
    assert len(rates) == 1
    row = rates[0]
    assert row.error_rate == 0.05
    assert row.throttle_rate == 0.02
    assert row.latency_p95_ms == 1500.0
    assert row.output_tokens_per_second is not None
    assert row.output_tokens_per_second_status == MissingDataState.AVAILABLE
    # 50000 tokens / (1.0s * 100 invocations) = 500 tokens/sec
    assert abs(row.output_tokens_per_second - 500.0) < 1e-6


def test_multiple_latency_series_do_not_average_percentiles() -> None:
    start = datetime.now(UTC) - timedelta(hours=1)
    end = datetime.now(UTC)
    # Same grain (same model/app) but two latency metric identities somehow present.
    a = MetricSeriesSummary(
        metric=_metric(MetricSemantic.INVOCATION_LATENCY, "InvocationLatency"),
        window_start=start,
        window_end=end,
        p95=1000.0,
        percentile_source="cloudwatch_window_extended_statistics",
    )
    b_metric = _metric(MetricSemantic.INVOCATION_LATENCY, "ModelLatency")
    b = MetricSeriesSummary(
        metric=b_metric,
        window_start=start,
        window_end=end,
        p95=3000.0,
        percentile_source="cloudwatch_window_extended_statistics",
    )
    rates = build_performance_rates([a, b], window_start=start, window_end=end)
    assert rates[0].latency_p95_ms is None
    assert "refusing to average percentiles" in str(rates[0].evidence.get("latency_percentile_note"))
