"""Classify trace spans into model / retrieval / tool / orchestration / app latency."""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import LatencySettings
from aws_ops_daemon.latency.api_catalog import assert_latency_operation_allowed
from aws_ops_daemon.latency.models import (
    LatencyComponent,
    SpanLatencyBreakdown,
    TraceSpanRecord,
)
from aws_ops_daemon.latency.query_controls import QueryBudget
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.latency.spans")

_MODEL_PATTERNS = (
    re.compile(r"bedrock.*invoke", re.I),
    re.compile(r"model\.?(invoke|latency|call)", re.I),
    re.compile(r"InvokeModel", re.I),
    re.compile(r"Converse", re.I),
)
_RETRIEVAL_PATTERNS = (
    re.compile(r"retriev", re.I),
    re.compile(r"knowledge.?base", re.I),
    re.compile(r"vector|opensearch|embedding", re.I),
)
_TOOL_PATTERNS = (
    re.compile(r"tool", re.I),
    re.compile(r"action.?group", re.I),
    re.compile(r"lambda", re.I),
    re.compile(r"function.?call", re.I),
)
_ORCH_PATTERNS = (
    re.compile(r"orchestr", re.I),
    re.compile(r"agent.?runtime", re.I),
    re.compile(r"agentcore", re.I),
    re.compile(r"planner|router", re.I),
)


def classify_span_name(name: str) -> LatencyComponent:
    for pattern in _MODEL_PATTERNS:
        if pattern.search(name):
            return LatencyComponent.MODEL
    for pattern in _RETRIEVAL_PATTERNS:
        if pattern.search(name):
            return LatencyComponent.RETRIEVAL
    for pattern in _TOOL_PATTERNS:
        if pattern.search(name):
            return LatencyComponent.TOOL
    for pattern in _ORCH_PATTERNS:
        if pattern.search(name):
            return LatencyComponent.ORCHESTRATION
    if re.search(r"app|handler|request|middleware", name, re.I):
        return LatencyComponent.APPLICATION
    return LatencyComponent.UNKNOWN


def build_span_breakdowns(spans: list[TraceSpanRecord]) -> list[SpanLatencyBreakdown]:
    grouped: dict[str, list[TraceSpanRecord]] = defaultdict(list)
    for span in spans:
        key = (
            f"{span.application or 'unknown-app'}|"
            f"{span.model_id or 'unknown-model'}|"
            f"{span.account_id or 'unknown-account'}|"
            f"{span.region or 'unknown-region'}"
        )
        grouped[key].append(span)

    results: list[SpanLatencyBreakdown] = []
    for grain_key, items in grouped.items():
        totals: dict[LatencyComponent, float] = defaultdict(float)
        for span in items:
            totals[span.component] += span.duration_ms
        known = (
            totals[LatencyComponent.MODEL]
            + totals[LatencyComponent.RETRIEVAL]
            + totals[LatencyComponent.TOOL]
            + totals[LatencyComponent.ORCHESTRATION]
            + totals[LatencyComponent.APPLICATION]
        )
        unknown = totals[LatencyComponent.UNKNOWN]
        total = known + unknown
        sample = items[0]
        results.append(
            SpanLatencyBreakdown(
                grain_key=grain_key,
                application=sample.application,
                model_id=sample.model_id,
                total_ms=total if total > 0 else None,
                model_ms=totals[LatencyComponent.MODEL] or None,
                retrieval_ms=totals[LatencyComponent.RETRIEVAL] or None,
                tool_ms=totals[LatencyComponent.TOOL] or None,
                orchestration_ms=totals[LatencyComponent.ORCHESTRATION] or None,
                application_ms=totals[LatencyComponent.APPLICATION] or None,
                unknown_ms=unknown or None,
                span_count=len(items),
                status=MissingDataState.AVAILABLE if items else MissingDataState.MISSING,
                evidence={"components_observed": sorted({s.component.value for s in items})},
            )
        )
    return results


class XRaySpanSource:
    """Optional X-Ray collector for span latency classification (feature-flagged)."""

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
        budget: QueryBudget,
        max_traces: int = 25,
    ) -> list[TraceSpanRecord]:
        if not self._settings.xray_spans_enabled:
            return []
        assert_latency_operation_allowed("xray", "GetTraceSummaries")
        assert_latency_operation_allowed("xray", "BatchGetTraces")

        session = self._session_factory.create_target_session(target)
        client = session.client("xray", region_name=target.region)
        trace_ids: list[str] = []
        token: str | None = None
        try:
            while len(trace_ids) < max_traces:
                kwargs: dict[str, Any] = {
                    "StartTime": budget.window_start,
                    "EndTime": budget.window_end,
                }
                if token:
                    kwargs["NextToken"] = token
                budget.xray_calls += 1
                response = client.get_trace_summaries(**kwargs)
                for summary in response.get("TraceSummaries") or []:
                    trace_id = summary.get("Id")
                    if trace_id:
                        trace_ids.append(str(trace_id))
                    if len(trace_ids) >= max_traces:
                        break
                token = response.get("NextToken")
                if not token:
                    break
        except Exception as exc:
            LOGGER.warning("X-Ray GetTraceSummaries failed: %s", exc)
            budget.notes.append(f"xray_summaries_failed:{type(exc).__name__}")
            return []

        spans: list[TraceSpanRecord] = []
        for chunk_start in range(0, len(trace_ids), 5):
            chunk = trace_ids[chunk_start : chunk_start + 5]
            try:
                budget.xray_calls += 1
                response = client.batch_get_traces(TraceIds=chunk)
            except Exception as exc:
                LOGGER.warning("X-Ray BatchGetTraces failed: %s", exc)
                budget.notes.append(f"xray_batch_failed:{type(exc).__name__}")
                continue
            for trace in response.get("Traces") or []:
                spans.extend(
                    _spans_from_trace(
                        trace,
                        account_id=target.account.account_id,
                        region=target.region,
                    )
                )
        return spans


def _spans_from_trace(
    trace: dict[str, Any],
    *,
    account_id: str,
    region: str,
) -> list[TraceSpanRecord]:
    spans: list[TraceSpanRecord] = []
    trace_id = str(trace.get("Id") or "unknown")
    for segment_doc in trace.get("Segments") or []:
        raw = segment_doc.get("Document")
        if not raw:
            continue
        try:
            document = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError:
            continue
        spans.extend(
            _walk_segment(
                document,
                trace_id=trace_id,
                account_id=account_id,
                region=region,
            )
        )
    return spans


def _walk_segment(
    document: dict[str, Any],
    *,
    trace_id: str,
    account_id: str,
    region: str,
) -> list[TraceSpanRecord]:
    results: list[TraceSpanRecord] = []
    name = str(document.get("name") or document.get("id") or "segment")
    start = document.get("start_time")
    end = document.get("end_time")
    duration_ms = 0.0
    start_dt = (
        datetime.fromtimestamp(float(start), tz=UTC)
        if isinstance(start, (int, float))
        else datetime.now(UTC)
    )
    if isinstance(start, (int, float)) and isinstance(end, (int, float)):
        duration_ms = max(0.0, (float(end) - float(start)) * 1000.0)
    annotations = document.get("annotations") or {}
    metadata = document.get("metadata") or {}
    model_id = (
        annotations.get("ModelId")
        or annotations.get("model_id")
        or _nested_get(metadata, "ModelId")
    )
    application = annotations.get("Application") or annotations.get("application")
    results.append(
        TraceSpanRecord(
            span_id=str(document.get("id") or f"{trace_id}:{name}"),
            trace_id=trace_id,
            name=name,
            component=classify_span_name(name),
            start_time=start_dt,
            duration_ms=duration_ms,
            account_id=account_id,
            region=region,
            model_id=str(model_id) if model_id else None,
            application=str(application) if application else None,
            attributes={"annotations": annotations} if annotations else {},
        )
    )
    for subsegment in document.get("subsegments") or []:
        if isinstance(subsegment, dict):
            results.extend(
                _walk_segment(
                    subsegment,
                    trace_id=trace_id,
                    account_id=account_id,
                    region=region,
                )
            )
    return results


def _nested_get(metadata: dict[str, Any], key: str) -> Any:
    if key in metadata:
        return metadata[key]
    for value in metadata.values():
        if isinstance(value, dict) and key in value:
            return value[key]
    return None
