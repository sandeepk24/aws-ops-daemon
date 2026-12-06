"""Normalize raw Bedrock invocation-log JSON into secure typed records."""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from typing import Any

from aws_ops_daemon.config.models import PromptAnalyticsSettings
from aws_ops_daemon.prompts.context_decompose import decompose_input_context_tokens
from aws_ops_daemon.prompts.fingerprint import HmacFingerprinter
from aws_ops_daemon.prompts.models import (
    LogSourceKind,
    NormalizedInvocationRecord,
    TokenCountBasis,
    UntrustedContentPolicy,
)
from aws_ops_daemon.prompts.parsing.adapters import adapt_invocation_bodies
from aws_ops_daemon.prompts.parsing.common import as_dict, detect_operation, first_int
from aws_ops_daemon.prompts.redaction import install_prompt_log_filter, redact_text
from aws_ops_daemon.prompts.untrusted import UntrustedText
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.prompts.parse")
install_prompt_log_filter()

_SESSION_META_KEYS = ("session_id", "SessionId", "sessionId", "x-session-id")
_TEMPLATE_META_KEYS = (
    "prompt_template_id",
    "PromptTemplateId",
    "promptTemplateId",
    "template_id",
    "x-prompt-template-id",
)
_KB_META_KEYS = (
    "knowledge_base_id",
    "KnowledgeBaseId",
    "knowledgeBaseId",
    "kb_id",
    "x-knowledge-base-id",
)


def parse_invocation_log_event(
    raw_event: dict[str, Any] | str,
    *,
    settings: PromptAnalyticsSettings,
    fingerprinter: HmacFingerprinter,
    source_kind: LogSourceKind,
    source_location: str | None = None,
    estimated_usd: float | None = None,
    estimated_usd_status: MissingDataState = MissingDataState.MISSING,
) -> NormalizedInvocationRecord:
    """Parse one invocation-log record.

    Prompt bodies are treated as untrusted data and are not persisted unless
    ``settings.persist_raw_content`` is explicitly enabled. Content inspection
    for redacted previews requires ``settings.allow_content_inspection``.
    """
    raw = as_dict(raw_event) if not isinstance(raw_event, dict) else raw_event
    if not raw and isinstance(raw_event, str):
        # Keep opaque; do not log the payload.
        LOGGER.warning("invocation log event was not valid JSON object")
        return _failed_record(
            source_kind=source_kind,
            source_location=source_location,
            warning="invalid_json_object",
        )

    operation = detect_operation(raw)
    model_id = _coerce_str(raw.get("modelId") or raw.get("model_id"))
    request_id = _coerce_str(raw.get("requestId") or raw.get("request_id"))
    account_id = _coerce_str(raw.get("accountId") or raw.get("account_id"))
    region = _coerce_str(raw.get("region"))
    timestamp = _parse_timestamp(raw.get("timestamp") or raw.get("time"))
    identity = as_dict(raw.get("identity"))
    principal_arn = _coerce_str(identity.get("arn") or raw.get("identityArn"))
    principal_fp, principal_kind = fingerprinter.principal_fingerprint(principal_arn)

    input_section = as_dict(raw.get("input"))
    output_section = as_dict(raw.get("output"))
    input_body = input_section.get("inputBodyJson")
    if input_body is None:
        input_body = input_section.get("body") or raw.get("inputBodyJson")
    output_body = output_section.get("outputBodyJson")
    if output_body is None:
        output_body = output_section.get("body") or raw.get("outputBodyJson")

    extracted = adapt_invocation_bodies(
        model_id=model_id,
        operation=operation.value,
        input_body=input_body,
        output_body=output_body,
        input_token_count=input_section.get("inputTokenCount"),
        output_token_count=output_section.get("outputTokenCount"),
    )

    combined_prompt = UntrustedText(
        "\n".join(
            part
            for part in (
                extracted.system_text.for_fingerprint(),
                extracted.history_text.for_fingerprint(),
                extracted.user_prompt_text.for_fingerprint(),
            )
            if part
        )
    )
    prompt_fp = fingerprinter.prompt_fingerprint(combined_prompt) if not combined_prompt.is_empty() else None
    prefix_fp = (
        fingerprinter.prefix_fingerprint(combined_prompt) if not combined_prompt.is_empty() else None
    )
    template_fp = (
        fingerprinter.template_fingerprint(combined_prompt) if not combined_prompt.is_empty() else None
    )
    request_fp = fingerprinter.request_fingerprint(
        [
            model_id or "",
            operation.value,
            combined_prompt.for_fingerprint(),
            extracted.output_text.for_fingerprint(),
        ]
    )

    request_metadata = _extract_request_metadata(raw)
    application = (
        request_metadata.get("Application")
        or request_metadata.get("application")
        or request_metadata.get("app")
    )
    session_id = _metadata_first(request_metadata, _SESSION_META_KEYS)
    prompt_template_id = _metadata_first(request_metadata, _TEMPLATE_META_KEYS)
    knowledge_base_id = _metadata_first(request_metadata, _KB_META_KEYS)

    latency_ms = first_int(
        raw.get("latency"),
        raw.get("latencyMs"),
        output_section.get("latencyMs"),
        as_dict(raw.get("inferenceMetrics")).get("latencyMs"),
    )
    latency_ms_f: float | None = float(latency_ms) if latency_ms is not None else None

    missing_fields: list[str] = []
    if not request_id:
        missing_fields.append("request_id")
    if not model_id:
        missing_fields.append("model_id")
    if not principal_arn:
        missing_fields.append("principal_arn")
    if extracted.input_tokens is None or extracted.output_tokens is None:
        missing_fields.append("token_counts")
    if latency_ms_f is None:
        missing_fields.append("latency_ms")
    if not application:
        missing_fields.append("application")

    input_token_basis = (
        TokenCountBasis.MEASURED if extracted.input_tokens is not None else TokenCountBasis.MISSING
    )
    output_token_basis = (
        TokenCountBasis.MEASURED if extracted.output_tokens is not None else TokenCountBasis.MISSING
    )
    context_components = decompose_input_context_tokens(
        measured_input_tokens=extracted.input_tokens,
        measured_output_tokens=extracted.output_tokens,
        measured_cache_read_tokens=extracted.cache_read_tokens,
        measured_cache_write_tokens=extracted.cache_write_tokens,
        system_prompt_chars=extracted.system_text.char_length or None,
        user_prompt_chars=extracted.user_prompt_text.char_length or None,
        history_chars=extracted.history_text.char_length or None,
        rag_context_chars=extracted.rag_context_chars or None,
        tool_definition_count=extracted.tool_definition_count or None,
        tool_result_chars=extracted.tool_result_chars or None,
        tool_definition_chars_proxy=extracted.tool_definition_chars or None,
    )

    content_policy = UntrustedContentPolicy.FINGERPRINT_ONLY
    redacted_preview = None
    raw_persisted = False
    if settings.persist_raw_content:
        # Still redact sensitive tokens even when raw persistence is explicitly enabled.
        redacted_preview = redact_text(combined_prompt, max_chars=120)
        raw_persisted = True
        content_policy = UntrustedContentPolicy.REDACTED_ONLY
    elif settings.allow_content_inspection and not combined_prompt.is_empty():
        # Authorized inspection: ephemeral redacted preview only — never raw bodies.
        redacted_preview = redact_text(combined_prompt, max_chars=120)
        content_policy = UntrustedContentPolicy.REDACTED_ONLY
        raw_persisted = False
    else:
        redacted_preview = None

    record_id = _record_id(request_id, timestamp, source_location, request_fp)
    return NormalizedInvocationRecord(
        record_id=record_id,
        request_id=request_id,
        session_id=session_id,
        prompt_template_id=prompt_template_id,
        knowledge_base_id=knowledge_base_id,
        model_id=model_id,
        operation=operation,
        timestamp=timestamp,
        account_id=account_id,
        region=region,
        # Persist only pseudonymous principal fingerprints — never raw ARNs.
        principal_arn=None,
        principal_kind=principal_kind,
        principal_fingerprint=principal_fp,
        application=application,
        request_metadata=request_metadata,
        input_tokens=extracted.input_tokens,
        output_tokens=extracted.output_tokens,
        cache_read_tokens=extracted.cache_read_tokens,
        cache_write_tokens=extracted.cache_write_tokens,
        input_token_basis=input_token_basis,
        output_token_basis=output_token_basis,
        context_components=context_components,
        latency_ms=latency_ms_f,
        system_prompt_chars=extracted.system_text.char_length or None,
        history_message_count=extracted.history_message_count or None,
        history_chars=extracted.history_text.char_length or None,
        user_prompt_chars=extracted.user_prompt_text.char_length or None,
        output_chars=extracted.output_text.char_length or None,
        tool_definition_count=extracted.tool_definition_count or None,
        tool_result_chars=extracted.tool_result_chars or None,
        rag_context_chars=extracted.rag_context_chars or None,
        prompt_fingerprint=prompt_fp,
        prompt_prefix_fingerprint=prefix_fp,
        prompt_template_fingerprint=template_fp,
        full_request_fingerprint=request_fp,
        estimated_usd=estimated_usd,
        estimated_usd_status=estimated_usd_status,
        source_kind=source_kind,
        source_location=source_location,
        schema_adapter=extracted.adapter_name,
        content_policy=content_policy,
        redacted_preview=redacted_preview,
        raw_content_persisted=raw_persisted,
        parse_warnings=list(extracted.warnings),
        missing_fields=missing_fields,
    )


def _failed_record(
    *,
    source_kind: LogSourceKind,
    source_location: str | None,
    warning: str,
) -> NormalizedInvocationRecord:
    return NormalizedInvocationRecord(
        record_id=hashlib.sha256(f"{source_location}:{warning}".encode()).hexdigest()[:32],
        timestamp=datetime.now(UTC),
        source_kind=source_kind,
        source_location=source_location,
        parse_warnings=[warning],
        missing_fields=["request_id", "model_id", "token_counts"],
        content_policy=UntrustedContentPolicy.FINGERPRINT_ONLY,
    )


def _parse_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, (int, float)):
        # Bedrock logs usually use milliseconds or seconds epoch.
        ts = float(value)
        if ts > 10_000_000_000:
            ts = ts / 1000.0
        return datetime.fromtimestamp(ts, tz=UTC)
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    return datetime.now(UTC)


def _extract_request_metadata(raw: dict[str, Any]) -> dict[str, str]:
    metadata: dict[str, str] = {}
    for key in ("requestMetadata", "metadata", "tags"):
        blob = as_dict(raw.get(key))
        for meta_key, meta_value in blob.items():
            if meta_value is None:
                continue
            metadata[str(meta_key)] = str(meta_value)[:256]
    return metadata


def _metadata_first(metadata: dict[str, str], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = metadata.get(key)
        if value:
            return value
    return None


def _coerce_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _record_id(
    request_id: str | None,
    timestamp: datetime,
    source_location: str | None,
    request_fp: str,
) -> str:
    basis = f"{request_id}|{timestamp.isoformat()}|{source_location}|{request_fp}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:40]
