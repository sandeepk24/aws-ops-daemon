"""Optional X-Ray span inspection for retrieval latency (passive only)."""

from __future__ import annotations

import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.rag.api_catalog import assert_rag_operation_allowed
from aws_ops_daemon.rag.query_controls import RagQueryBudget
from aws_ops_daemon.rag.sources.logs import PassiveRetrievalEvent

LOGGER = logging.getLogger("aws_ops_daemon.rag.traces")


class PassiveRetrievalTraceSource:
    def __init__(self, settings: RagSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def collect(
        self,
        *,
        target: SessionTarget,
        budget: RagQueryBudget,
    ) -> list[PassiveRetrievalEvent]:
        if not self._settings.xray_traces_enabled:
            return []
        assert_rag_operation_allowed("xray", "GetTraceSummaries")
        assert_rag_operation_allowed("xray", "BatchGetTraces")

        session = self._session_factory.create_target_session(target)
        client = session.client("xray", region_name=target.region)
        events: list[PassiveRetrievalEvent] = []
        try:
            summaries = client.get_trace_summaries(
                StartTime=budget.window_start,
                EndTime=budget.window_end,
                FilterExpression='service("bedrock") OR annotation.knowledgeBaseId OR "Retrieve"',
            )
            budget.xray_calls += 1
        except Exception as exc:
            LOGGER.warning("GetTraceSummaries failed: %s", exc)
            budget.notes.append(f"xray_summaries_failed:{type(exc).__name__}")
            return []

        trace_ids = [
            item.get("Id")
            for item in (summaries.get("TraceSummaries") or [])
            if item.get("Id")
        ][:25]
        if not trace_ids:
            return []

        try:
            traces = client.batch_get_traces(TraceIds=trace_ids)
            budget.xray_calls += 1
        except Exception as exc:
            LOGGER.warning("BatchGetTraces failed: %s", exc)
            budget.notes.append(f"xray_batch_failed:{type(exc).__name__}")
            return []

        for trace in traces.get("Traces") or []:
            for segment_doc in trace.get("Segments") or []:
                document = segment_doc.get("Document")
                parsed = _parse_segment(document)
                if parsed is not None:
                    events.append(parsed)
        return events


def _parse_segment(document: Any) -> PassiveRetrievalEvent | None:
    if document is None:
        return None
    payload: dict[str, Any]
    if isinstance(document, str):
        import json

        try:
            loaded = json.loads(document)
        except json.JSONDecodeError:
            return None
        if not isinstance(loaded, dict):
            return None
        payload = loaded
    elif isinstance(document, dict):
        payload = document
    else:
        return None

    name = str(payload.get("name") or "").lower()
    annotations = payload.get("annotations") or {}
    metadata = payload.get("metadata") or {}
    if "retrieve" not in name and "knowledge" not in name and not annotations.get("knowledgeBaseId"):
        return None

    duration_ms = None
    if payload.get("start_time") is not None and payload.get("end_time") is not None:
        try:
            duration_ms = (float(payload["end_time"]) - float(payload["start_time"])) * 1000.0
        except (TypeError, ValueError):
            duration_ms = None

    return PassiveRetrievalEvent(
        knowledge_base_id=str(annotations.get("knowledgeBaseId") or metadata.get("knowledgeBaseId") or "")
        or None,
        rerank_latency_ms=None,
        attributes={"span_name": payload.get("name"), "duration_ms": duration_ms},
        source="xray",
    )
