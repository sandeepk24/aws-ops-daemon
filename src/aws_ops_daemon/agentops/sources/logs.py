"""Parse application / OpenTelemetry agent logs into span records."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

from aws_ops_daemon.agentops.api_catalog import assert_agentops_operation_allowed
from aws_ops_daemon.agentops.classify import classify_span_name, fingerprint_tool_arguments
from aws_ops_daemon.agentops.models import AgentSpanRecord
from aws_ops_daemon.agentops.query_controls import AgentOpsQueryBudget
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AgentOpsSettings

LOGGER = logging.getLogger("aws_ops_daemon.agentops.logs")


class AgentLogSource:
    def __init__(self, settings: AgentOpsSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def collect(self, *, target: SessionTarget, budget: AgentOpsQueryBudget) -> list[AgentSpanRecord]:
        if not self._settings.cloudwatch_logs_enabled:
            budget.notes.append("agentops_logs_disabled")
            return []
        groups = list(self._settings.cloudwatch_log_group_names)
        if not groups:
            # Fall back to prompt analytics groups when configured.
            budget.notes.append("no_agentops_log_groups_configured")
            return []
        assert_agentops_operation_allowed("logs", "FilterLogEvents")
        session = self._session_factory.create_target_session(target)
        client = session.client("logs", region_name=target.region)
        spans: list[AgentSpanRecord] = []
        start_ms = int(budget.window_start.timestamp() * 1000)
        end_ms = int(budget.window_end.timestamp() * 1000)
        for group in groups:
            try:
                paginator = client.get_paginator("filter_log_events")
                for page in paginator.paginate(
                    logGroupName=group,
                    startTime=start_ms,
                    endTime=end_ms,
                    filterPattern='"trace_id" "span_id" ? "agent" ? "tool" ? "otel"',
                ):
                    events = page.get("events") or []
                    accepted = budget.accept_log_events(len(events))
                    for item in events[:accepted]:
                        parsed = parse_agent_log_message(
                            item.get("message") or "",
                            account_id=target.account.account_id,
                            region=target.region,
                            event_time=_ms_to_dt(item.get("timestamp")),
                        )
                        if parsed is not None:
                            spans.append(parsed)
                    if budget.log_events_accepted >= self._settings.max_log_events_per_run:
                        break
            except Exception as exc:
                LOGGER.warning("FilterLogEvents failed for %s: %s", group, exc)
                budget.notes.append(f"agent_log_filter_failed:{group}:{type(exc).__name__}")
        return spans


def parse_agent_log_message(
    message: str,
    *,
    account_id: str | None = None,
    region: str | None = None,
    event_time: datetime | None = None,
) -> AgentSpanRecord | None:
    payload = _coerce_json(message)
    if payload is None:
        return None
    trace_id = _find(payload, ("trace_id", "traceId", "bedrock.telemetry.trace_id"))
    span_id = _find(payload, ("span_id", "spanId", "id"))
    if not trace_id or not span_id:
        return None
    name = str(payload.get("name") or payload.get("span_name") or payload.get("event") or "span")
    parent = _find(payload, ("parent_span_id", "parentSpanId", "parent_id"))
    attributes = payload.get("attributes") if isinstance(payload.get("attributes"), dict) else payload
    kind = classify_span_name(name, attributes if isinstance(attributes, dict) else {})
    tool_args = None
    tool_result_chars = None
    if isinstance(attributes, dict):
        tool_args = attributes.get("tool.arguments") or attributes.get("arguments")
        tool_result_chars = _as_int(attributes.get("tool.result_chars") or attributes.get("result_chars"))
    duration = _as_float(payload.get("duration_ms") or payload.get("durationMs"))
    success = payload.get("success")
    if success is None and payload.get("status"):
        success = str(payload.get("status")).upper() in {"OK", "SUCCESS", "COMPLETE"}
    return AgentSpanRecord(
        span_id=str(span_id),
        trace_id=str(trace_id),
        parent_span_id=str(parent) if parent else None,
        name=name,
        kind=kind,
        start_time=event_time,
        duration_ms=duration,
        status=str(payload.get("status")) if payload.get("status") is not None else None,
        success=bool(success) if success is not None else None,
        agent_id=_find(payload, ("agent_id", "bedrock.telemetry.agent_id")),
        session_id=_find(payload, ("session_id", "bedrock.telemetry.session_id")),
        model_id=_find(payload, ("model_id", "aws.bedrock.model_id")),
        tool_name=_find(payload, ("tool_name", "tool.name")),
        tool_arguments_fingerprint=fingerprint_tool_arguments(tool_args),
        tool_result_chars=tool_result_chars,
        input_tokens=_as_int(payload.get("input_tokens") or (attributes or {}).get("bedrock.tokens.input")),
        output_tokens=_as_int(
            payload.get("output_tokens") or (attributes or {}).get("bedrock.tokens.output")
        ),
        account_id=account_id,
        region=region,
        source="logs",
        attributes={"keys": sorted(payload.keys())[:20]},
    )


def _coerce_json(message: str) -> dict[str, Any] | None:
    text = message.strip()
    if not text:
        return None
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return None
        try:
            value = json.loads(match.group(0))
            return value if isinstance(value, dict) else None
        except json.JSONDecodeError:
            return None


def _find(payload: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        if key in payload and payload[key] is not None:
            return str(payload[key])
        attrs = payload.get("attributes")
        if isinstance(attrs, dict) and key in attrs and attrs[key] is not None:
            return str(attrs[key])
    return None


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _as_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _ms_to_dt(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(value) / 1000.0, tz=UTC)
    except (TypeError, ValueError, OSError):
        return None
