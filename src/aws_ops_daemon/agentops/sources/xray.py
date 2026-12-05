"""Collect AgentCore / agent execution spans from X-Ray (read-only)."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

from aws_ops_daemon.agentops.api_catalog import assert_agentops_operation_allowed
from aws_ops_daemon.agentops.classify import classify_span_name, fingerprint_tool_arguments
from aws_ops_daemon.agentops.models import AgentSpanRecord
from aws_ops_daemon.agentops.query_controls import AgentOpsQueryBudget
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AgentOpsSettings

LOGGER = logging.getLogger("aws_ops_daemon.agentops.xray")


class AgentXRayTraceSource:
    def __init__(self, settings: AgentOpsSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def collect(self, *, target: SessionTarget, budget: AgentOpsQueryBudget) -> list[AgentSpanRecord]:
        if not self._settings.xray_traces_enabled:
            budget.notes.append("xray_traces_disabled")
            return []
        assert_agentops_operation_allowed("xray", "GetTraceSummaries")
        assert_agentops_operation_allowed("xray", "BatchGetTraces")
        session = self._session_factory.create_target_session(target)
        client = session.client("xray", region_name=target.region)

        try:
            summaries = client.get_trace_summaries(
                StartTime=budget.window_start,
                EndTime=budget.window_end,
                FilterExpression=(
                    'service("bedrock") OR service("agentcore") OR annotation.agent_id '
                    'OR "InvokeAgent" OR "agent_execution" OR "tool_call"'
                ),
            )
        except Exception as exc:
            LOGGER.warning("GetTraceSummaries failed: %s", exc)
            budget.notes.append(f"xray_summaries_failed:{type(exc).__name__}")
            return []

        trace_ids = [
            item.get("Id")
            for item in (summaries.get("TraceSummaries") or [])
            if item.get("Id")
        ]
        spans: list[AgentSpanRecord] = []
        for offset in range(0, len(trace_ids), 5):
            batch = []
            for trace_id in trace_ids[offset : offset + 5]:
                if not budget.can_fetch_trace():
                    budget.notes.append("trace budget exhausted")
                    break
                batch.append(trace_id)
                budget.record_trace()
            if not batch:
                break
            try:
                response = client.batch_get_traces(TraceIds=batch)
            except Exception as exc:
                budget.notes.append(f"xray_batch_failed:{type(exc).__name__}")
                continue
            for trace in response.get("Traces") or []:
                trace_id = str(trace.get("Id") or "")
                for segment in trace.get("Segments") or []:
                    spans.extend(
                        _parse_segment_document(
                            segment.get("Document"),
                            trace_id=trace_id,
                            account_id=target.account.account_id,
                            region=target.region,
                        )
                    )
        return spans


def _parse_segment_document(
    document: Any,
    *,
    trace_id: str,
    account_id: str,
    region: str,
) -> list[AgentSpanRecord]:
    payload = _coerce_payload(document)
    if payload is None:
        return []
    records: list[AgentSpanRecord] = []
    records.extend(_segment_to_spans(payload, trace_id=trace_id, account_id=account_id, region=region))
    for sub in payload.get("subsegments") or []:
        if isinstance(sub, dict):
            records.extend(
                _segment_to_spans(
                    sub,
                    trace_id=trace_id,
                    account_id=account_id,
                    region=region,
                    default_parent=str(payload.get("id") or "") or None,
                )
            )
    return records


def _segment_to_spans(
    payload: dict[str, Any],
    *,
    trace_id: str,
    account_id: str,
    region: str,
    default_parent: str | None = None,
) -> list[AgentSpanRecord]:
    span_id = str(payload.get("id") or "")
    if not span_id:
        return []
    name = str(payload.get("name") or "segment")
    annotations = payload.get("annotations") or {}
    metadata = _flatten_metadata(payload.get("metadata") or {})
    attributes = {**annotations, **metadata}
    parent = (
        str(payload.get("parent_id") or "")
        or str(annotations.get("parent_span_id") or "")
        or default_parent
    )
    start = _epoch_to_dt(payload.get("start_time"))
    end = _epoch_to_dt(payload.get("end_time"))
    duration = None
    if start and end:
        duration = max(0.0, (end - start).total_seconds() * 1000.0)
    error = bool(payload.get("error") or payload.get("fault"))
    success = False if error else (True if end else None)
    kind = classify_span_name(name, attributes)
    tool_args = (
        attributes.get("tool.arguments")
        or attributes.get("bedrock.tool.arguments")
        or attributes.get("input")
    )
    return [
        AgentSpanRecord(
            span_id=span_id,
            trace_id=trace_id or str(payload.get("trace_id") or attributes.get("trace_id") or ""),
            parent_span_id=parent or None,
            name=name,
            kind=kind,
            start_time=start,
            end_time=end,
            duration_ms=duration,
            status="ERROR" if error else "OK",
            success=success,
            agent_id=_as_str(attributes.get("bedrock.telemetry.agent_id") or attributes.get("agent_id")),
            session_id=_as_str(
                attributes.get("bedrock.telemetry.session_id") or attributes.get("session_id")
            ),
            model_id=_as_str(attributes.get("model_id") or attributes.get("aws.bedrock.model_id")),
            tool_name=_as_str(attributes.get("tool.name") or attributes.get("bedrock.tool.name")),
            tool_arguments_fingerprint=fingerprint_tool_arguments(tool_args),
            tool_result_chars=_as_int(
                attributes.get("tool.result_chars") or attributes.get("bedrock.tool.result_chars")
            ),
            input_tokens=_as_int(
                attributes.get("bedrock.tokens.input") or attributes.get("input_tokens")
            ),
            output_tokens=_as_int(
                attributes.get("bedrock.tokens.output") or attributes.get("output_tokens")
            ),
            account_id=account_id,
            region=region,
            source="xray",
            attributes={k: attributes[k] for k in list(attributes)[:30]},
        )
    ]


def _coerce_payload(document: Any) -> dict[str, Any] | None:
    if document is None:
        return None
    if isinstance(document, dict):
        return document
    if isinstance(document, str):
        try:
            loaded = json.loads(document)
        except json.JSONDecodeError:
            return None
        return loaded if isinstance(loaded, dict) else None
    return None


def _flatten_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for namespace, values in metadata.items():
        if isinstance(values, dict):
            for key, value in values.items():
                flat[f"{namespace}.{key}" if namespace else str(key)] = value
        else:
            flat[str(namespace)] = values
    return flat


def _epoch_to_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        from datetime import UTC

        return datetime.fromtimestamp(float(value), tz=UTC)
    except (TypeError, ValueError, OSError):
        return None


def _as_str(value: Any) -> str | None:
    return str(value) if value is not None else None


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
