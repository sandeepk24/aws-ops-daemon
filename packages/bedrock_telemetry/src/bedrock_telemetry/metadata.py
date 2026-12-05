"""Build Bedrock requestMetadata maps from sanitized telemetry context."""

from __future__ import annotations

from typing import Mapping

from bedrock_telemetry.context import TelemetryContext, get_context
from bedrock_telemetry.sanitize import sanitize_metadata_key, sanitize_metadata_value

# Bedrock requestMetadata keys emitted by this SDK (string values only).
REQUEST_METADATA_KEYS: tuple[str, ...] = (
    "app_id",
    "environment",
    "agent_id",
    "tenant_id",
    "user_id",
    "session_id",
    "trace_id",
    "prompt_template_id",
    "prompt_version",
)


def build_request_metadata(
    context: TelemetryContext | None = None,
    *,
    existing: Mapping[str, str] | None = None,
    overrides: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return a sanitized requestMetadata dict safe to pass to Bedrock APIs.

    Existing caller-supplied metadata is preserved when keys are safe. Unsafe
    keys/values (PII/PHI/secrets) are dropped rather than forwarded.
    """
    ctx = (context or get_context()).sanitized()
    metadata: dict[str, str] = {}

    for key, value in (existing or {}).items():
        safe_key = sanitize_metadata_key(str(key))
        safe_value = sanitize_metadata_value(value)
        if safe_key and safe_value:
            metadata[safe_key] = safe_value

    field_map = {
        "app_id": ctx.app_id,
        "environment": ctx.environment,
        "agent_id": ctx.agent_id,
        "tenant_id": ctx.tenant_id,
        "user_id": ctx.user_id,
        "session_id": ctx.session_id,
        "trace_id": ctx.trace_id,
        "prompt_template_id": ctx.prompt_template_id,
        "prompt_version": ctx.prompt_version,
    }
    for key, value in field_map.items():
        if value:
            metadata[key] = value

    for key, value in ctx.extra.items():
        safe_key = sanitize_metadata_key(key)
        if safe_key and safe_key not in metadata:
            metadata[safe_key] = value

    for key, value in (overrides or {}).items():
        safe_key = sanitize_metadata_key(str(key))
        safe_value = sanitize_metadata_value(value)
        if safe_key and safe_value:
            metadata[safe_key] = safe_value

    return metadata


def merge_request_metadata_into_kwargs(kwargs: dict, context: TelemetryContext | None = None) -> dict:
    """Return a shallow-copied kwargs with sanitized requestMetadata merged in.

    Does not mutate the caller's dict. Does not invent API parameters beyond
    ``requestMetadata``.
    """
    copied = dict(kwargs)
    existing = copied.get("requestMetadata")
    if existing is not None and not isinstance(existing, Mapping):
        # Leave unexpected shapes untouched to avoid changing API behavior.
        return copied
    copied["requestMetadata"] = build_request_metadata(
        context,
        existing=dict(existing) if isinstance(existing, Mapping) else None,
    )
    return copied
