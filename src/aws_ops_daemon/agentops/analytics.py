"""Detect AgentOps anti-patterns and compute cost / critical-path metrics."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from aws_ops_daemon.agentops.models import (
    AgentExecutionGraph,
    AgentFinding,
    ExecutionCostMetrics,
    FindingCategory,
    SpanKind,
    TraceCompleteness,
)
from aws_ops_daemon.config.models import AgentOpsSettings
from aws_ops_daemon.schemas.common import MissingDataState


def analyze_execution_graphs(
    graphs: list[AgentExecutionGraph],
    settings: AgentOpsSettings,
    *,
    insights: list[dict[str, Any]] | None = None,
) -> tuple[list[AgentFinding], list[ExecutionCostMetrics]]:
    findings: list[AgentFinding] = []
    costs: list[ExecutionCostMetrics] = []
    for graph in graphs:
        findings.extend(_findings_for_graph(graph, settings))
        costs.append(_cost_for_graph(graph, settings))
    findings.extend(_findings_from_insights(insights or []))
    return findings, costs


def _findings_for_graph(graph: AgentExecutionGraph, settings: AgentOpsSettings) -> list[AgentFinding]:
    findings: list[AgentFinding] = []
    spans = graph.spans
    model_spans = [s for s in spans if s.kind == SpanKind.MODEL]
    if len(model_spans) >= settings.excessive_model_invocations_threshold:
        findings.append(
            _finding(
                graph.trace_id,
                FindingCategory.EXCESSIVE_MODEL_INVOCATIONS,
                "Excessive model invocations per request",
                f"{len(model_spans)} model spans observed in one trace "
                f"(threshold={settings.excessive_model_invocations_threshold}).",
                "high",
                {"model_span_count": len(model_spans)},
            )
        )

    tool_groups: dict[tuple[str | None, str | None], list[str]] = defaultdict(list)
    for span in spans:
        if span.kind == SpanKind.TOOL and span.tool_arguments_fingerprint:
            tool_groups[(span.tool_name, span.tool_arguments_fingerprint)].append(span.span_id)
    for (tool_name, fingerprint), span_ids in tool_groups.items():
        if len(span_ids) >= settings.repeated_tool_call_min_count:
            findings.append(
                _finding(
                    graph.trace_id,
                    FindingCategory.REPEATED_TOOL_CALLS,
                    "Repeated tool calls with identical arguments",
                    f"Tool {tool_name or 'unknown'} repeated {len(span_ids)} times with the same argument fingerprint.",
                    "medium",
                    {"tool_name": tool_name, "count": len(span_ids), "fingerprint": fingerprint},
                )
            )

    # Loop detection: cyclic name sequences among sequential same-agent children.
    name_cycle = _detect_name_cycles([s.name for s in spans], settings.loop_cycle_min_count)
    if name_cycle:
        findings.append(
            _finding(
                graph.trace_id,
                FindingCategory.EXECUTION_LOOP,
                "Agent execution loop detected",
                f"Repeated span-name cycle observed: {' -> '.join(name_cycle)}.",
                "high",
                {"cycle": name_cycle},
            )
        )

    retries = [s for s in spans if s.kind == SpanKind.RETRY]
    if len(retries) >= settings.retry_amplification_threshold:
        findings.append(
            _finding(
                graph.trace_id,
                FindingCategory.RETRY_AMPLIFICATION,
                "Retry amplification",
                f"{len(retries)} retry spans observed (threshold={settings.retry_amplification_threshold}).",
                "medium",
                {"retry_span_count": len(retries)},
            )
        )

    planners = [s for s in spans if s.kind == SpanKind.PLANNER]
    supervisors = [s for s in spans if s.kind == SpanKind.SUPERVISOR]
    if planners and len(model_spans) <= 1 and not any(s.kind == SpanKind.TOOL for s in spans):
        findings.append(
            _finding(
                graph.trace_id,
                FindingCategory.UNNECESSARY_PLANNER,
                "Planner invocation without subsequent tool work",
                "Planner spans ran without observed tool or multi-step model work.",
                "low",
                {"planner_count": len(planners)},
            )
        )
    if supervisors and len({s.agent_id for s in spans if s.agent_id}) <= 1:
        findings.append(
            _finding(
                graph.trace_id,
                FindingCategory.UNNECESSARY_SUPERVISOR,
                "Supervisor overhead on single-agent execution",
                "Supervisor/orchestrator spans observed while only one agent_id is present.",
                "low",
                {"supervisor_count": len(supervisors)},
            )
        )

    comms = [s for s in spans if s.kind == SpanKind.COMMUNICATION]
    agent_ids = {s.agent_id for s in spans if s.agent_id}
    if len(comms) >= settings.multi_agent_hop_threshold or len(agent_ids) >= settings.multi_agent_hop_threshold:
        findings.append(
            _finding(
                graph.trace_id,
                FindingCategory.MULTI_AGENT_OVERHEAD,
                "Multi-agent communication overhead",
                f"{len(comms)} communication spans / {len(agent_ids)} agents observed.",
                "medium",
                {"communication_spans": len(comms), "agent_count": len(agent_ids)},
            )
        )

    if _has_sequential_independent_tools(graph):
        findings.append(
            _finding(
                graph.trace_id,
                FindingCategory.SEQUENTIAL_INDEPENDENT,
                "Sequential independent operations",
                "Sibling tool spans appear independent but ran sequentially on the critical path.",
                "medium",
                {},
            )
        )

    for span in spans:
        if span.kind == SpanKind.TOOL and (span.tool_result_chars or 0) >= settings.large_tool_result_chars_threshold:
            findings.append(
                _finding(
                    graph.trace_id,
                    FindingCategory.LARGE_TOOL_RESULT,
                    "Large tool-result payload",
                    f"Tool span {span.name} returned ~{span.tool_result_chars} characters.",
                    "medium",
                    {"span_id": span.span_id, "tool_result_chars": span.tool_result_chars},
                )
            )

    failed_with_tokens = [
        s
        for s in spans
        if s.success is False and ((s.input_tokens or 0) + (s.output_tokens or 0)) > 0
    ]
    if failed_with_tokens:
        findings.append(
            _finding(
                graph.trace_id,
                FindingCategory.FAILED_WITH_TOKEN_COST,
                "Failed requests that still consume tokens",
                f"{len(failed_with_tokens)} failed span(s) still reported token usage.",
                "high",
                {"failed_span_ids": [s.span_id for s in failed_with_tokens[:10]]},
            )
        )

    total_ms = _total_latency_ms(graph)
    if total_ms is not None and total_ms >= settings.long_running_session_ms_threshold:
        findings.append(
            _finding(
                graph.trace_id,
                FindingCategory.LONG_RUNNING_SESSION,
                "Long-running agent session",
                f"Trace duration ~{total_ms:.0f}ms exceeds threshold "
                f"{settings.long_running_session_ms_threshold:.0f}ms.",
                "medium",
                {"total_latency_ms": total_ms},
            )
        )
    return findings


def _cost_for_graph(graph: AgentExecutionGraph, settings: AgentOpsSettings) -> ExecutionCostMetrics:
    input_tokens = sum(s.input_tokens or 0 for s in graph.spans)
    output_tokens = sum(s.output_tokens or 0 for s in graph.spans)
    iterations = max(
        1,
        sum(1 for s in graph.spans if s.kind in {SpanKind.MODEL, SpanKind.PLANNER, SpanKind.AGENT}),
    )
    estimated = None
    status = MissingDataState.MISSING
    notes = [
        "AgentCore/OTel span costs are estimates and must not enter FinOps actual totals.",
    ]
    if graph.completeness == TraceCompleteness.INCOMPLETE:
        notes.append("cost_partial_due_to_incomplete_trace")
    if settings.estimated_input_token_usd is not None and settings.estimated_output_token_usd is not None:
        estimated = (
            input_tokens * settings.estimated_input_token_usd
            + output_tokens * settings.estimated_output_token_usd
        )
        # Operator-configured rates are not Pricing API evidence — keep PARTIAL.
        status = MissingDataState.PARTIAL
        notes.append(
            "operator_configured_token_usd_rates_not_pricing_api; "
            "must not enter FinOps actual totals"
        )
    elif any(s.estimated_usd is not None for s in graph.spans):
        estimated = sum(s.estimated_usd or 0.0 for s in graph.spans)
        status = MissingDataState.PARTIAL
        notes.append("used_span_level_estimated_usd_fields")
    else:
        notes.append("token_usd_rates_missing")

    success = None
    if any(s.success is False for s in graph.spans):
        success = False
    elif graph.spans and all(s.success is True for s in graph.spans if s.success is not None):
        success = True

    cost_per_success = estimated if success is True else None
    tokens_per_iteration = (input_tokens + output_tokens) / float(iterations)
    return ExecutionCostMetrics(
        trace_id=graph.trace_id,
        total_estimated_usd=estimated,
        successful_task=success,
        cost_per_successful_task_usd=cost_per_success,
        input_tokens=input_tokens or None,
        output_tokens=output_tokens or None,
        tokens_per_iteration=tokens_per_iteration,
        iteration_count=iterations,
        critical_path_latency_ms=_critical_path_ms(graph),
        total_latency_ms=_total_latency_ms(graph),
        cost_basis="estimated",
        cost_status=status,
        notes=notes,
    )


def _critical_path_ms(graph: AgentExecutionGraph) -> float | None:
    """Longest root-to-leaf duration using observed durations only (no fabricated spans)."""
    by_id = {s.span_id: s for s in graph.spans}
    children: dict[str, list[str]] = defaultdict(list)
    for edge in graph.edges:
        if edge.confirmed and edge.parent_span_id and edge.parent_span_id in by_id:
            children[edge.parent_span_id].append(edge.child_span_id)

    memo: dict[str, float] = {}

    def _dfs(span_id: str) -> float:
        if span_id in memo:
            return memo[span_id]
        span = by_id.get(span_id)
        if span is None or span.duration_ms is None:
            memo[span_id] = 0.0
            return 0.0
        child_best = 0.0
        for child in children.get(span_id, []):
            child_best = max(child_best, _dfs(child))
        memo[span_id] = span.duration_ms + child_best
        return memo[span_id]

    if not graph.root_span_ids:
        durations = [s.duration_ms for s in graph.spans if s.duration_ms is not None]
        return max(durations) if durations else None
    return max((_dfs(root) for root in graph.root_span_ids), default=None)


def _total_latency_ms(graph: AgentExecutionGraph) -> float | None:
    starts = [s.start_time for s in graph.spans if s.start_time is not None]
    ends = []
    for span in graph.spans:
        if span.end_time is not None:
            ends.append(span.end_time)
        elif span.start_time is not None and span.duration_ms is not None:
            from datetime import timedelta

            ends.append(span.start_time + timedelta(milliseconds=span.duration_ms))
    if starts and ends:
        return max(0.0, (max(ends) - min(starts)).total_seconds() * 1000.0)
    durations = [s.duration_ms for s in graph.spans if s.duration_ms is not None]
    return sum(durations) if durations else None


def _has_sequential_independent_tools(graph: AgentExecutionGraph) -> bool:
    by_parent: dict[str | None, list] = defaultdict(list)
    for span in graph.spans:
        if span.kind == SpanKind.TOOL:
            by_parent[span.parent_span_id].append(span)
    for siblings in by_parent.values():
        if len(siblings) < 2:
            continue
        timed = [s for s in siblings if s.start_time is not None and s.duration_ms is not None]
        if len(timed) < 2:
            continue
        timed.sort(key=lambda s: s.start_time)  # type: ignore[arg-type, return-value]
        # If each starts after the previous ends, they were serialized.
        serialized = True
        for left, right in zip(timed, timed[1:], strict=False):
            from datetime import timedelta

            left_end = left.start_time + timedelta(milliseconds=left.duration_ms or 0)
            if right.start_time < left_end:  # overlap => already parallel
                serialized = False
                break
        if serialized:
            return True
    return False


def _detect_name_cycles(names: list[str], min_count: int) -> list[str] | None:
    if len(names) < min_count * 2:
        return None
    for size in range(1, min(6, len(names) // min_count) + 1):
        for start in range(0, len(names) - size * min_count + 1):
            pattern = names[start : start + size]
            ok = True
            for repeat in range(1, min_count):
                chunk = names[start + size * repeat : start + size * (repeat + 1)]
                if chunk != pattern:
                    ok = False
                    break
            if ok and any(pattern):
                return pattern
    return None


def _findings_from_insights(insights: list[dict[str, Any]]) -> list[AgentFinding]:
    findings: list[AgentFinding] = []
    for insight in insights:
        insight_id = str(insight.get("agent_insight_id") or "unknown")
        findings.append(
            AgentFinding(
                finding_id=f"insight:{insight_id}",
                category=FindingCategory.EXECUTION_LOOP
                if "loop" in str(insight.get("type") or "").lower()
                else FindingCategory.RETRY_AMPLIFICATION,
                trace_id=str((insight.get("sample_sessions") or ["agentcore-insight"])[0]),
                title=str(insight.get("name") or "AgentCore insight"),
                summary=str(insight.get("description") or insight.get("type") or "AgentCore insight"),
                severity="medium",
                evidence={
                    "source": "agentcore_insight",
                    "affected_session_count": insight.get("affected_session_count"),
                    "root_causes": insight.get("root_causes"),
                },
            )
        )
    return findings


def _finding(
    trace_id: str,
    category: FindingCategory,
    title: str,
    summary: str,
    severity: str,
    evidence: dict[str, Any],
) -> AgentFinding:
    return AgentFinding(
        finding_id=f"{category.value}:{trace_id}",
        category=category,
        trace_id=trace_id,
        title=title,
        summary=summary,
        severity=severity,
        evidence=evidence,
    )
