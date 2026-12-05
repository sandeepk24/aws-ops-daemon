"""Extract token usage and latency signals from Bedrock responses."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class UsageMetrics:
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    latency_ms: float | None = None
    success: bool | None = None


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _first_int(*values: Any) -> int | None:
    for value in values:
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def extract_usage(response: Any) -> UsageMetrics:
    """Best-effort extraction from Converse / InvokeModel style responses."""
    if not isinstance(response, dict):
        return UsageMetrics(success=True)

    usage = _as_dict(response.get("usage"))
    headers = _as_dict(response.get("ResponseMetadata")).get("HTTPHeaders") or {}
    if not isinstance(headers, dict):
        headers = {}

    input_tokens = _first_int(
        usage.get("inputTokens"),
        usage.get("input_tokens"),
        response.get("inputTokenCount"),
    )
    output_tokens = _first_int(
        usage.get("outputTokens"),
        usage.get("output_tokens"),
        response.get("outputTokenCount"),
    )
    cache_read = _first_int(
        usage.get("cacheReadInputTokens"),
        usage.get("cache_read_input_tokens"),
        usage.get("cacheReadInputTokenCount"),
    )
    cache_write = _first_int(
        usage.get("cacheWriteInputTokens"),
        usage.get("cache_creation_input_tokens"),
        usage.get("cacheWriteInputTokenCount"),
    )
    latency = None
    for key in ("x-amzn-bedrock-invocation-latency", "x-amzn-bedrock-latency-ms"):
        if key in headers:
            latency = _first_int(headers.get(key))
            break
    if latency is None:
        metrics = _as_dict(response.get("metrics"))
        latency = _first_int(metrics.get("latencyMs"), response.get("latencyMs"))

    status = _as_dict(response.get("ResponseMetadata")).get("HTTPStatusCode")
    success = True if status is None else int(status) < 400
    return UsageMetrics(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        latency_ms=float(latency) if latency is not None else None,
        success=success,
    )


def extract_usage_from_stream_events(events: list[Any]) -> UsageMetrics:
    """Aggregate usage from collected ConverseStream / InvokeModel stream events."""
    input_tokens = output_tokens = cache_read = cache_write = None
    latency = None
    success = True
    for event in events:
        if not isinstance(event, dict):
            continue
        if "metadata" in event and isinstance(event["metadata"], dict):
            meta = event["metadata"]
            usage = _as_dict(meta.get("usage"))
            input_tokens = _first_int(input_tokens, usage.get("inputTokens"))
            output_tokens = _first_int(output_tokens, usage.get("outputTokens"))
            cache_read = _first_int(cache_read, usage.get("cacheReadInputTokens"))
            cache_write = _first_int(cache_write, usage.get("cacheWriteInputTokens"))
            metrics = _as_dict(meta.get("metrics"))
            latency = _first_int(latency, metrics.get("latencyMs"))
        if "internalServerException" in event or "modelStreamErrorException" in event:
            success = False
        # InvokeModelWithResponseStream chunk payload envelopes vary; keep best-effort.
        chunk = event.get("chunk")
        if isinstance(chunk, dict) and isinstance(chunk.get("bytes"), (bytes, bytearray, str)):
            continue
    return UsageMetrics(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        latency_ms=float(latency) if latency is not None else None,
        success=success,
    )
