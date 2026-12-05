from datetime import UTC, datetime, timedelta

from aws_ops_daemon.agentops.analytics import analyze_execution_graphs
from aws_ops_daemon.agentops.classify import classify_span_name, fingerprint_tool_arguments
from aws_ops_daemon.agentops.graph import reconstruct_execution_graphs
from aws_ops_daemon.agentops.models import AgentSpanRecord, FindingCategory, SpanKind, TraceCompleteness
from aws_ops_daemon.agentops.recommendations import generate_agentops_recommendations
from aws_ops_daemon.agentops.visualize import build_dependency_graphs, build_waterfalls
from aws_ops_daemon.config.models import AgentOpsSettings


def _span(
    span_id: str,
    *,
    parent: str | None = None,
    name: str = "span",
    kind: SpanKind = SpanKind.OTHER,
    start_offset_ms: float = 0,
    duration_ms: float = 10,
    **kwargs,
) -> AgentSpanRecord:
    start = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(milliseconds=start_offset_ms)
    return AgentSpanRecord(
        span_id=span_id,
        trace_id="trace-1",
        parent_span_id=parent,
        name=name,
        kind=kind,
        start_time=start,
        end_time=start + timedelta(milliseconds=duration_ms),
        duration_ms=duration_ms,
        success=kwargs.pop("success", True),
        source="test",
        **kwargs,
    )


def test_classify_and_fingerprint() -> None:
    assert classify_span_name("bedrock.model_call") == SpanKind.MODEL
    assert classify_span_name("tool.search") == SpanKind.TOOL
    assert fingerprint_tool_arguments({"q": "a", "n": 1}) == fingerprint_tool_arguments(
        {"n": 1, "q": "a"}
    )


def test_incomplete_trace_never_fabricates_parent() -> None:
    spans = [
        _span("child", parent="missing-parent", name="tool.x", kind=SpanKind.TOOL),
        _span("root", name="agent", kind=SpanKind.AGENT, start_offset_ms=0, duration_ms=50),
    ]
    graphs = reconstruct_execution_graphs(spans)
    assert len(graphs) == 1
    graph = graphs[0]
    assert graph.completeness == TraceCompleteness.INCOMPLETE
    assert "missing-parent" in graph.missing_parent_span_ids
    assert all(span.span_id != "missing-parent" or span.name == "MISSING" for span in graph.spans)
    assert not any(span.span_id == "missing-parent" for span in graph.spans)


def test_findings_costs_waterfall_and_recommendations() -> None:
    spans = [
        _span("root", name="agent", kind=SpanKind.AGENT, duration_ms=200),
        _span("m1", parent="root", name="model", kind=SpanKind.MODEL, start_offset_ms=1, input_tokens=10, output_tokens=5),
        _span("m2", parent="root", name="model", kind=SpanKind.MODEL, start_offset_ms=20, input_tokens=10, output_tokens=5),
        _span("m3", parent="root", name="model", kind=SpanKind.MODEL, start_offset_ms=40, input_tokens=10, output_tokens=5),
        _span(
            "t1",
            parent="root",
            name="tool.search",
            kind=SpanKind.TOOL,
            start_offset_ms=60,
            duration_ms=30,
            tool_name="search",
            tool_arguments_fingerprint="abc",
            tool_result_chars=60_000,
        ),
        _span(
            "t2",
            parent="root",
            name="tool.search",
            kind=SpanKind.TOOL,
            start_offset_ms=95,
            duration_ms=30,
            tool_name="search",
            tool_arguments_fingerprint="abc",
        ),
        _span(
            "fail",
            parent="root",
            name="model.fail",
            kind=SpanKind.MODEL,
            start_offset_ms=130,
            success=False,
            input_tokens=100,
            output_tokens=0,
        ),
        _span("r1", parent="root", name="retry", kind=SpanKind.RETRY, start_offset_ms=150),
        _span("r2", parent="root", name="retry", kind=SpanKind.RETRY, start_offset_ms=160),
        _span("r3", parent="root", name="retry", kind=SpanKind.RETRY, start_offset_ms=170),
    ]
    # Add loop pattern names
    spans.extend(
        [
            _span("l1", parent="root", name="plan", kind=SpanKind.PLANNER, start_offset_ms=180),
            _span("l2", parent="root", name="act", kind=SpanKind.TOOL, start_offset_ms=185),
            _span("l3", parent="root", name="plan", kind=SpanKind.PLANNER, start_offset_ms=190),
            _span("l4", parent="root", name="act", kind=SpanKind.TOOL, start_offset_ms=195),
            _span("l5", parent="root", name="plan", kind=SpanKind.PLANNER, start_offset_ms=200),
            _span("l6", parent="root", name="act", kind=SpanKind.TOOL, start_offset_ms=205),
        ]
    )
    settings = AgentOpsSettings(
        excessive_model_invocations_threshold=3,
        estimated_input_token_usd=0.0001,
        estimated_output_token_usd=0.0002,
    )
    graphs = reconstruct_execution_graphs(spans)
    findings, costs = analyze_execution_graphs(graphs, settings)
    categories = {f.category for f in findings}
    assert FindingCategory.EXCESSIVE_MODEL_INVOCATIONS in categories
    assert FindingCategory.REPEATED_TOOL_CALLS in categories
    assert FindingCategory.LARGE_TOOL_RESULT in categories
    assert FindingCategory.FAILED_WITH_TOKEN_COST in categories
    assert FindingCategory.RETRY_AMPLIFICATION in categories
    assert costs[0].total_estimated_usd is not None
    assert costs[0].critical_path_latency_ms is not None

    waterfalls = build_waterfalls(graphs)
    deps = build_dependency_graphs(graphs)
    assert waterfalls[0].mermaid
    assert deps[0].mermaid
    assert graphs[0].completeness == TraceCompleteness.COMPLETE

    recs = generate_agentops_recommendations(findings, costs)
    assert recs
    assert any(r.category == "deterministic_workflows" for r in recs)
