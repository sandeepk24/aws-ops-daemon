"""Classify agent spans into model/tool/planner/supervisor/retry kinds."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from aws_ops_daemon.agentops.models import SpanKind

_MODEL = re.compile(r"model|invoke|converse|llm|bedrock\.model", re.I)
_TOOL = re.compile(r"tool|action.?group|function.?call|lambda", re.I)
_PLANNER = re.compile(r"planner|plan\.|reasoning", re.I)
_SUPERVISOR = re.compile(r"supervisor|orchestrat|router", re.I)
_AGENT = re.compile(r"agent|agentcore|runtime", re.I)
_RETRY = re.compile(r"retry|backoff|reattempt", re.I)
_RETRIEVAL = re.compile(r"retriev|knowledge.?base|rag", re.I)
_COMM = re.compile(r"handoff|delegate|message.?pass|multi.?agent|a2a", re.I)


def classify_span_name(name: str, attributes: dict[str, Any] | None = None) -> SpanKind:
    attrs = attributes or {}
    explicit = str(attrs.get("bedrock.span.kind") or attrs.get("span.kind") or "").lower()
    mapping = {
        "model": SpanKind.MODEL,
        "tool": SpanKind.TOOL,
        "planner": SpanKind.PLANNER,
        "supervisor": SpanKind.SUPERVISOR,
        "agent": SpanKind.AGENT,
        "retry": SpanKind.RETRY,
        "retrieval": SpanKind.RETRIEVAL,
        "communication": SpanKind.COMMUNICATION,
    }
    if explicit in mapping:
        return mapping[explicit]

    for pattern, kind in (
        (_RETRY, SpanKind.RETRY),
        (_PLANNER, SpanKind.PLANNER),
        (_SUPERVISOR, SpanKind.SUPERVISOR),
        (_COMM, SpanKind.COMMUNICATION),
        (_MODEL, SpanKind.MODEL),
        (_TOOL, SpanKind.TOOL),
        (_RETRIEVAL, SpanKind.RETRIEVAL),
        (_AGENT, SpanKind.AGENT),
    ):
        if pattern.search(name):
            return kind
    return SpanKind.UNKNOWN


def fingerprint_tool_arguments(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
            text = json.dumps(parsed, sort_keys=True, separators=(",", ":"))
        except json.JSONDecodeError:
            pass
    else:
        try:
            text = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
        except TypeError:
            text = str(value)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
