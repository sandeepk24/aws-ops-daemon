"""Reconstruct agent execution graphs from span parent-child relationships.

Never fabricates missing spans. Incomplete traces are marked when parents are
absent or the graph cannot be rooted confidently.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime

from aws_ops_daemon.agentops.models import (
    AgentExecutionGraph,
    AgentSpanRecord,
    ExecutionEdge,
    TraceCompleteness,
)


def reconstruct_execution_graphs(spans: list[AgentSpanRecord]) -> list[AgentExecutionGraph]:
    by_trace: dict[str, list[AgentSpanRecord]] = defaultdict(list)
    for span in spans:
        if span.trace_id:
            by_trace[span.trace_id].append(span)

    graphs: list[AgentExecutionGraph] = []
    for trace_id, items in sorted(by_trace.items()):
        graphs.append(_build_graph(trace_id, items))
    return graphs


def _build_graph(trace_id: str, spans: list[AgentSpanRecord]) -> AgentExecutionGraph:
    # Deduplicate by span_id preferring records with more timing evidence.
    ranked = sorted(
        spans,
        key=lambda s: (
            0 if s.duration_ms is not None else 1,
            0 if s.start_time is not None else 1,
            s.source,
        ),
    )
    unique: dict[str, AgentSpanRecord] = {}
    for span in ranked:
        unique.setdefault(span.span_id, span)
    nodes = list(unique.values())
    ids = {span.span_id for span in nodes}

    edges: list[ExecutionEdge] = []
    missing_parents: list[str] = []
    children: dict[str | None, list[str]] = defaultdict(list)

    for span in nodes:
        parent = span.parent_span_id
        if parent and parent not in ids:
            missing_parents.append(parent)
            # Keep an explicit incomplete edge marker without inventing the parent node.
            edges.append(
                ExecutionEdge(
                    parent_span_id=parent,
                    child_span_id=span.span_id,
                    relationship="missing_parent",
                    confirmed=False,
                )
            )
            children[None].append(span.span_id)
        else:
            edges.append(
                ExecutionEdge(
                    parent_span_id=parent,
                    child_span_id=span.span_id,
                    relationship="parent_child",
                    confirmed=True,
                )
            )
            children[parent].append(span.span_id)

    root_ids = [span.span_id for span in nodes if not span.parent_span_id or span.parent_span_id not in ids]
    # Orphans: spans that are not reachable from any root through confirmed edges only.
    reachable: set[str] = set()

    def _walk(span_id: str) -> None:
        if span_id in reachable:
            return
        reachable.add(span_id)
        for child in children.get(span_id, []):
            _walk(child)

    for root in root_ids:
        _walk(root)
    orphan_ids = sorted(ids - reachable)

    notes: list[str] = []
    if missing_parents:
        notes.append(
            f"incomplete_trace: {len(set(missing_parents))} missing parent span(s); "
            "no fabricated steps were inserted"
        )
    if orphan_ids:
        notes.append(f"orphan_spans:{len(orphan_ids)}")
    if not root_ids:
        notes.append("no_root_span_observed")

    completeness = TraceCompleteness.COMPLETE
    if missing_parents or orphan_ids or not root_ids:
        completeness = TraceCompleteness.INCOMPLETE
    elif any(span.start_time is None or span.duration_ms is None for span in nodes):
        completeness = TraceCompleteness.PARTIAL
        notes.append("partial_timing_metadata")

    return AgentExecutionGraph(
        trace_id=trace_id,
        root_span_ids=sorted(set(root_ids)),
        spans=sorted(
            nodes,
            key=lambda s: (
                s.start_time is None,
                s.start_time or datetime.min.replace(tzinfo=UTC),
                s.span_id,
            ),
        ),
        edges=edges,
        completeness=completeness,
        missing_parent_span_ids=sorted(set(missing_parents)),
        orphan_span_ids=orphan_ids,
        notes=notes,
    )
