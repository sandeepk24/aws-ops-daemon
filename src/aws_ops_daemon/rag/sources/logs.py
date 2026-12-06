"""Passive retrieval analysis from application / Bedrock invocation logs.

Never calls Retrieve or RetrieveAndGenerate. Parses existing log events only.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.rag.api_catalog import assert_rag_operation_allowed
from aws_ops_daemon.rag.query_controls import RagQueryBudget

LOGGER = logging.getLogger("aws_ops_daemon.rag.logs")

_CHUNK_ID_KEYS = ("chunkId", "chunk_id", "metadata.x-amz-bedrock-kb-chunk-id", "id")


@dataclass
class PassiveRetrievalEvent:
    knowledge_base_id: str | None = None
    application: str | None = None
    top_k: int | None = None
    returned_chunks: int | None = None
    returned_context_chars: int | None = None
    rag_context_tokens: int | None = None
    empty_result: bool = False
    failure: bool = False
    duplicate_chunk_count: int = 0
    retrieval_latency_ms: float | None = None
    rerank_latency_ms: float | None = None
    source: str = "logs"
    attributes: dict[str, Any] = field(default_factory=dict)


class PassiveRetrievalLogSource:
    def __init__(self, settings: RagSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def collect(
        self,
        *,
        target: SessionTarget,
        log_group_names: list[str],
        budget: RagQueryBudget,
    ) -> list[PassiveRetrievalEvent]:
        if not self._settings.passive_logs_enabled:
            budget.notes.append("passive_logs_disabled")
            return []
        if not log_group_names:
            budget.notes.append("no_log_groups_configured_for_rag_passive_analysis")
            return []

        assert_rag_operation_allowed("logs", "FilterLogEvents")
        session = self._session_factory.create_target_session(target)
        client = session.client("logs", region_name=target.region)

        events: list[PassiveRetrievalEvent] = []
        start_ms = int(budget.window_start.timestamp() * 1000)
        end_ms = int(budget.window_end.timestamp() * 1000)

        for group in log_group_names:
            if budget.log_events_truncated:
                break
            try:
                paginator = client.get_paginator("filter_log_events")
                for page in paginator.paginate(
                    logGroupName=group,
                    startTime=start_ms,
                    endTime=end_ms,
                    filterPattern='"knowledgeBaseId" "retrieval" ? "Retrieve" ? "rag"',
                ):
                    raw_events = page.get("events") or []
                    accepted = budget.accept_log_events(len(raw_events))
                    for item in raw_events[:accepted]:
                        parsed = parse_retrieval_log_message(item.get("message") or "")
                        if parsed is not None:
                            events.append(parsed)
                    if budget.log_events_truncated:
                        break
            except Exception as exc:
                LOGGER.warning("FilterLogEvents failed for %s: %s", group, exc)
                budget.notes.append(f"filter_log_events_failed:{group}:{type(exc).__name__}")
        return events


def parse_retrieval_log_message(message: str) -> PassiveRetrievalEvent | None:
    """Best-effort parse of retrieval-related log payloads."""
    payload = _coerce_json(message)
    if payload is None:
        if not _looks_like_retrieval(message):
            return None
        return PassiveRetrievalEvent(attributes={"raw_match": True})

    if not _looks_like_retrieval_payload(payload):
        return None

    kb_id = _find_str(payload, ("knowledgeBaseId", "knowledge_base_id", "kbId"))
    application = _find_str(
        payload,
        ("Application", "application", "app", "requestMetadata.Application"),
    )
    if application is None:
        metadata = payload.get("requestMetadata") or payload.get("metadata") or {}
        if isinstance(metadata, dict):
            application = _find_str(metadata, ("Application", "application", "app"))
    top_k = _extract_top_k(payload)
    chunks = _extract_chunks(payload)
    returned = len(chunks) if chunks is not None else _find_int(payload, ("resultCount", "returnedResults"))
    context_chars = None
    if chunks:
        context_chars = sum(len(str(c.get("content") or c.get("text") or "")) for c in chunks)
    tokens = _find_int(payload, ("ragContextTokens", "rag_context_tokens", "contextTokens"))
    if tokens is None and context_chars is not None:
        tokens = max(1, context_chars // 4)

    duplicate = 0
    if chunks:
        ids = [_chunk_id(c) for c in chunks]
        ids = [i for i in ids if i]
        if ids:
            duplicate = len(ids) - len(set(ids))

    empty = bool(returned == 0) or bool(payload.get("emptyResult") or payload.get("empty_result"))
    failure = bool(
        payload.get("error")
        or payload.get("failure")
        or str(payload.get("status") or "").upper() in {"FAILED", "ERROR"}
    )
    rerank = _find_float(payload, ("rerankLatencyMs", "rerank_latency_ms", "rerankingLatencyMs"))
    retrieval_latency = _find_float(
        payload, ("retrievalLatencyMs", "latencyMs", "durationMs", "latency_ms")
    )

    return PassiveRetrievalEvent(
        knowledge_base_id=kb_id,
        application=application,
        top_k=top_k,
        returned_chunks=returned,
        returned_context_chars=context_chars,
        rag_context_tokens=tokens,
        empty_result=empty,
        failure=failure,
        duplicate_chunk_count=duplicate,
        retrieval_latency_ms=retrieval_latency,
        rerank_latency_ms=rerank,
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


def _looks_like_retrieval(message: str) -> bool:
    lowered = message.lower()
    return any(token in lowered for token in ("retrieve", "knowledgebase", "rag", "retrieval"))


def _looks_like_retrieval_payload(payload: dict[str, Any]) -> bool:
    blob = json.dumps(payload).lower()
    return any(token in blob for token in ("retrieve", "knowledgebase", "rag", "retrieval", "numberofresults"))


def _extract_top_k(payload: dict[str, Any]) -> int | None:
    direct = _find_int(payload, ("numberOfResults", "topK", "top_k", "maxResults"))
    if direct is not None:
        return direct
    retrieval = payload.get("retrievalConfiguration") or payload.get("vectorSearchConfiguration") or {}
    if isinstance(retrieval, dict):
        return _find_int(retrieval, ("numberOfResults", "topK", "overrideSearchType"))
    return None


def _extract_chunks(payload: dict[str, Any]) -> list[dict[str, Any]] | None:
    for key in ("retrievalResults", "results", "chunks", "documents", "citations"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return None


def _chunk_id(chunk: dict[str, Any]) -> str | None:
    for key in _CHUNK_ID_KEYS:
        if "." in key:
            cur: Any = chunk
            for part in key.split("."):
                if not isinstance(cur, dict):
                    cur = None
                    break
                cur = cur.get(part)
            if cur:
                return str(cur)
        elif chunk.get(key):
            return str(chunk.get(key))
    metadata = chunk.get("metadata") or {}
    if isinstance(metadata, dict):
        for key in ("x-amz-bedrock-kb-chunk-id", "chunkId", "id"):
            if metadata.get(key):
                return str(metadata.get(key))
    content = str(chunk.get("content") or chunk.get("text") or "")
    return content[:64] if content else None


def _find_str(payload: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = payload.get(key)
        if value is not None:
            return str(value)
    return None


def _find_int(payload: dict[str, Any], keys: tuple[str, ...]) -> int | None:
    for key in keys:
        value = payload.get(key)
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _find_float(payload: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        value = payload.get(key)
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None
