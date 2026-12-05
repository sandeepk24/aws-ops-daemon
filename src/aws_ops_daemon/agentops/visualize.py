"""Build execution waterfalls and agent dependency graphs from observed spans only."""

from __future__ import annotations

from aws_ops_daemon.agentops.models import (
    AgentDependencyGraph,
    AgentExecutionGraph,
    ExecutionWaterfall,
    TraceCompleteness,
    WaterfallSpan,
)


def build_waterfalls(graphs: list[AgentExecutionGraph]) -> list[ExecutionWaterfall]:
    return [_waterfall_for_graph(graph) for graph in graphs]


def build_dependency_graphs(graphs: list[AgentExecutionGraph]) -> list[AgentDependencyGraph]:
    return [_dependency_for_graph(graph) for graph in graphs]


def _waterfall_for_graph(graph: AgentExecutionGraph) -> ExecutionWaterfall:
    timed = [s for s in graph.spans if s.start_time is not None and s.duration_ms is not None]
    notes = list(graph.notes)
    if graph.completeness != TraceCompleteness.COMPLETE:
        notes.append("waterfall excludes fabricated spans for missing parents")
    if not timed:
        return ExecutionWaterfall(
            trace_id=graph.trace_id,
            completeness=graph.completeness,
            total_duration_ms=None,
            spans=[],
            mermaid=None,
            notes=notes + ["insufficient_timing_for_waterfall"],
        )

    origin = min(s.start_time for s in timed if s.start_time is not None)
    depth_by_id = _depths(graph)
    water_spans: list[WaterfallSpan] = []
    for span in timed:
        assert span.start_time is not None and span.duration_ms is not None
        incomplete = bool(
            span.parent_span_id and span.parent_span_id in graph.missing_parent_span_ids
        )
        water_spans.append(
            WaterfallSpan(
                span_id=span.span_id,
                parent_span_id=span.parent_span_id,
                name=span.name,
                kind=span.kind,
                offset_ms=max(0.0, (span.start_time - origin).total_seconds() * 1000.0),
                duration_ms=span.duration_ms,
                depth=depth_by_id.get(span.span_id, 0),
                incomplete=incomplete,
            )
        )
    water_spans.sort(key=lambda item: (item.offset_ms, item.depth, item.span_id))
    total = max((item.offset_ms + item.duration_ms) for item in water_spans)
    mermaid = _waterfall_mermaid(graph.trace_id, water_spans)
    return ExecutionWaterfall(
        trace_id=graph.trace_id,
        completeness=graph.completeness,
        total_duration_ms=total,
        spans=water_spans,
        mermaid=mermaid,
        notes=notes,
    )


def _dependency_for_graph(graph: AgentExecutionGraph) -> AgentDependencyGraph:
    nodes = []
    for span in graph.spans:
        nodes.append(
            {
                "id": span.span_id,
                "label": span.name,
                "kind": span.kind.value,
                "agent_id": span.agent_id,
                "tool_name": span.tool_name,
                "incomplete_parent": span.parent_span_id in graph.missing_parent_span_ids
                if span.parent_span_id
                else False,
            }
        )
    # Explicit placeholders for missing parents — labeled incomplete, not invented work.
    for missing in graph.missing_parent_span_ids:
        nodes.append(
            {
                "id": missing,
                "label": "MISSING_PARENT",
                "kind": "missing",
                "incomplete": True,
            }
        )
    edges = []
    for edge in graph.edges:
        if edge.parent_span_id is None:
            continue
        edges.append(
            {
                "source": edge.parent_span_id,
                "target": edge.child_span_id,
                "confirmed": edge.confirmed,
                "relationship": edge.relationship,
            }
        )
    mermaid = _dependency_mermaid(graph.trace_id, nodes, edges)
    return AgentDependencyGraph(
        trace_id=graph.trace_id,
        nodes=nodes,
        edges=edges,
        mermaid=mermaid,
        completeness=graph.completeness,
        notes=list(graph.notes),
    )


def _depths(graph: AgentExecutionGraph) -> dict[str, int]:
    children: dict[str, list[str]] = {}
    for edge in graph.edges:
        if edge.confirmed and edge.parent_span_id:
            children.setdefault(edge.parent_span_id, []).append(edge.child_span_id)
    depths: dict[str, int] = {}

    def _walk(span_id: str, depth: int) -> None:
        if span_id in depths and depths[span_id] <= depth:
            return
        depths[span_id] = depth
        for child in children.get(span_id, []):
            _walk(child, depth + 1)

    for root in graph.root_span_ids:
        _walk(root, 0)
    for span in graph.spans:
        depths.setdefault(span.span_id, 0)
    return depths


def _waterfall_mermaid(trace_id: str, spans: list[WaterfallSpan]) -> str:
    lines = ["gantt", f"    title Agent execution waterfall {trace_id}", "    dateFormat X", "    axisFormat %s"]
    for span in spans:
        safe = _safe_label(span.name)
        start = int(span.offset_ms)
        end = int(span.offset_ms + max(span.duration_ms, 1.0))
        suffix = " (incomplete)" if span.incomplete else ""
        lines.append(f"    {safe}{suffix} :{start},{end}")
    return "\n".join(lines)


def _dependency_mermaid(
    trace_id: str,
    nodes: list[dict],
    edges: list[dict],
) -> str:
    lines = ["flowchart TD", f"    %% dependency graph for {trace_id}"]
    for node in nodes:
        label = _safe_label(str(node.get("label") or node["id"]))
        if node.get("kind") == "missing" or node.get("incomplete"):
            lines.append(f"    { _node_id(node['id']) }[{label} MISSING]")
            lines.append(f"    style { _node_id(node['id']) } stroke-dasharray: 5 5")
        else:
            lines.append(f"    { _node_id(node['id']) }[{label}]")
    for edge in edges:
        arrow = "-->" if edge.get("confirmed") else "-.->"
        lines.append(
            f"    {_node_id(edge['source'])} {arrow} {_node_id(edge['target'])}"
        )
    return "\n".join(lines)


def _safe_label(value: str) -> str:
    return value.replace('"', "'")[:48]


def _node_id(value: str) -> str:
    return "n" + "".join(ch if ch.isalnum() else "_" for ch in value)[:40]
