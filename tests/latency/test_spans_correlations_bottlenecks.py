from datetime import UTC, datetime, timedelta

from aws_ops_daemon.config.models import LatencySettings
from aws_ops_daemon.latency.bottlenecks import detect_latency_bottlenecks
from aws_ops_daemon.latency.correlations import build_latency_correlations
from aws_ops_daemon.latency.models import (
    LatencyComponent,
    MetricNamespaceFamily,
    PerformanceRates,
    TraceSpanRecord,
)
from aws_ops_daemon.latency.spans import build_span_breakdowns, classify_span_name
from aws_ops_daemon.schemas.common import MissingDataState


def test_classify_span_components() -> None:
    assert classify_span_name("Bedrock.InvokeModel") == LatencyComponent.MODEL
    assert classify_span_name("KnowledgeBase.Retrieve") == LatencyComponent.RETRIEVAL
    assert classify_span_name("ActionGroup.Lambda") == LatencyComponent.TOOL
    assert classify_span_name("AgentCore.Orchestrator") == LatencyComponent.ORCHESTRATION
    assert classify_span_name("App.RequestHandler") == LatencyComponent.APPLICATION


def test_span_breakdown_and_bottleneck_evidence() -> None:
    start = datetime.now(UTC)
    spans = [
        TraceSpanRecord(
            span_id="1",
            trace_id="t1",
            name="Bedrock.InvokeModel",
            component=LatencyComponent.MODEL,
            start_time=start,
            duration_ms=800.0,
            application="checkout",
            model_id="anthropic.claude",
        ),
        TraceSpanRecord(
            span_id="2",
            trace_id="t1",
            name="KnowledgeBase.Retrieve",
            component=LatencyComponent.RETRIEVAL,
            start_time=start,
            duration_ms=200.0,
            application="checkout",
            model_id="anthropic.claude",
        ),
    ]
    breakdowns = build_span_breakdowns(spans)
    assert len(breakdowns) == 1
    assert breakdowns[0].model_ms == 800.0
    assert breakdowns[0].retrieval_ms == 200.0

    settings = LatencySettings(bottleneck_share_threshold=0.3, high_latency_p95_ms_threshold=1000.0)
    findings = detect_latency_bottlenecks([], breakdowns, settings)
    assert any(f.component == LatencyComponent.MODEL and f.share_of_total == 0.8 for f in findings)


def test_correlations_and_model_bottlenecks() -> None:
    rates = [
        PerformanceRates(
            grain_key="a",
            model_id="model-a",
            application="app",
            namespace_family=MetricNamespaceFamily.BEDROCK,
            input_tokens=1000,
            output_tokens=100,
            throttle_rate=0.0,
            latency_p95_ms=1000,
            status=MissingDataState.AVAILABLE,
        ),
        PerformanceRates(
            grain_key="b",
            model_id="model-b",
            application="app",
            namespace_family=MetricNamespaceFamily.BEDROCK,
            input_tokens=5000,
            output_tokens=500,
            throttle_rate=0.1,
            latency_p95_ms=8000,
            status=MissingDataState.AVAILABLE,
        ),
        PerformanceRates(
            grain_key="c",
            model_id="model-c",
            application="app",
            namespace_family=MetricNamespaceFamily.BEDROCK,
            input_tokens=9000,
            output_tokens=900,
            throttle_rate=0.2,
            latency_p95_ms=12000,
            status=MissingDataState.AVAILABLE,
        ),
    ]
    findings = build_latency_correlations(rates)
    drivers = {f.driver for f in findings}
    assert "prompt_size" in drivers
    assert "model_choice" in drivers
    assert "throttling" in drivers

    settings = LatencySettings(
        high_latency_p95_ms_threshold=5000.0,
        high_throttle_rate_threshold=0.05,
    )
    bottlenecks = detect_latency_bottlenecks(rates, [], settings)
    scopes = {f.scope for f in bottlenecks}
    assert "model" in scopes
    assert "application" in scopes
    assert any("throttle" in f.message.lower() for f in bottlenecks)
