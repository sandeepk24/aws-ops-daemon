"""Aggregate passive retrieval telemetry into typed stats."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.rag.models import RetrievalPassiveStats
from aws_ops_daemon.rag.sources.logs import PassiveRetrievalEvent
from aws_ops_daemon.schemas.common import MissingDataState


def analyze_passive_retrieval(
    events: list[PassiveRetrievalEvent],
    metric_aggregates: dict[str, dict[str, float | None]],
    settings: RagSettings,
    *,
    vector_utilization_by_kb: dict[str, float | None] | None = None,
) -> list[RetrievalPassiveStats]:
    by_kb: dict[str | None, list[PassiveRetrievalEvent]] = defaultdict(list)
    for event in events:
        by_kb[event.knowledge_base_id].append(event)

    kb_keys = set(by_kb.keys()) | set(metric_aggregates.keys()) | set(
        (vector_utilization_by_kb or {}).keys()
    )
    if not kb_keys:
        return [
            RetrievalPassiveStats(
                knowledge_base_id=None,
                status=MissingDataState.MISSING,
                evidence={"reason": "no_passive_retrieval_telemetry"},
            )
        ]

    results: list[RetrievalPassiveStats] = []
    for kb_id in sorted(kb_keys, key=lambda value: (value is None, value or "")):
        kb_events = by_kb.get(kb_id) or []
        metrics = metric_aggregates.get(kb_id or "_account") or metric_aggregates.get("_account") or {}
        stats = _stats_for_kb(kb_id, kb_events, metrics, settings, vector_utilization_by_kb or {})
        results.append(stats)
    return results


def _stats_for_kb(
    kb_id: str | None,
    events: list[PassiveRetrievalEvent],
    metrics: dict[str, float | None],
    settings: RagSettings,
    vector_util: dict[str, float | None],
) -> RetrievalPassiveStats:
    evidence: dict[str, Any] = {
        "event_count": len(events),
        "metric_keys": sorted(metrics.keys()),
    }
    if not events and not metrics:
        return RetrievalPassiveStats(
            knowledge_base_id=kb_id,
            status=MissingDataState.MISSING,
            evidence=evidence,
        )

    requests = metrics.get("invocations")
    if requests is None and events:
        requests = float(len(events))

    empty_rate = None
    failure_rate = None
    if events:
        empty_rate = sum(1 for e in events if e.empty_result) / len(events)
        failure_rate = sum(1 for e in events if e.failure) / len(events)
    elif metrics:
        invocations = float(metrics.get("invocations") or 0.0)
        errors = float(metrics.get("error_count") or 0.0)
        if invocations > 0:
            failure_rate = errors / invocations

    top_ks = [e.top_k for e in events if e.top_k is not None]
    returned = [e.returned_chunks for e in events if e.returned_chunks is not None]
    context_chars = [e.returned_context_chars for e in events if e.returned_context_chars is not None]
    tokens = [e.rag_context_tokens for e in events if e.rag_context_tokens is not None]
    dup_rates = []
    for event in events:
        if event.returned_chunks and event.returned_chunks > 0:
            dup_rates.append(event.duplicate_chunk_count / event.returned_chunks)
    rerank = [e.rerank_latency_ms for e in events if e.rerank_latency_ms is not None]
    event_latencies = [e.retrieval_latency_ms for e in events if e.retrieval_latency_ms is not None]
    span_latencies = [
        float(e.attributes["duration_ms"])
        for e in events
        if e.attributes.get("duration_ms") is not None
    ]
    apps = sorted({e.application for e in events if e.application})

    avg_top_k = _avg(top_ks)
    if avg_top_k is None and settings.default_top_k_assumption is not None:
        avg_top_k = float(settings.default_top_k_assumption)
        evidence["top_k_assumed"] = True

    latency = metrics.get("latency_ms")
    if latency is None:
        latency = _avg(event_latencies) if event_latencies else _avg(span_latencies)

    status = MissingDataState.AVAILABLE if events and metrics else MissingDataState.PARTIAL
    if not events and metrics:
        status = MissingDataState.PARTIAL
        evidence["missing"] = "log_or_trace_retrieval_details"
    if events and not metrics:
        status = MissingDataState.PARTIAL
        evidence["missing"] = "cloudwatch_kb_metrics"
    if avg_top_k is not None and avg_top_k >= settings.excessive_top_k_threshold:
        evidence["excessive_top_k"] = True

    return RetrievalPassiveStats(
        knowledge_base_id=kb_id,
        application=apps[0] if len(apps) == 1 else None,
        retrieval_requests=requests,
        empty_result_rate=empty_rate,
        failure_rate=failure_rate,
        avg_top_k=avg_top_k,
        avg_returned_chunks=_avg(returned),
        avg_returned_context_chars=_avg(context_chars),
        avg_rag_context_tokens=_avg(tokens),
        duplicate_chunk_rate=_avg(dup_rates),
        retrieval_latency_ms=latency,
        rerank_latency_ms=_avg(rerank) if rerank else None,
        rerank_estimated_usd=None,
        rerank_cost_status=MissingDataState.MISSING,
        vector_utilization=vector_util.get(kb_id) if kb_id else None,
        status=status,
        evidence={**evidence, "applications": apps},
    )


def _avg(values: list[float] | list[int]) -> float | None:
    if not values:
        return None
    return float(sum(values) / len(values))
