"""Optional Boto3 Bedrock Runtime client wrapper.

Preserves underlying client behavior and retry configuration. Telemetry is
fail-open and never alters response payloads.
"""

from __future__ import annotations

import time
from typing import Any

from bedrock_telemetry.boto3.streaming import bind_span_completion, wrap_stream_response
from bedrock_telemetry.context import TelemetryContext, get_context
from bedrock_telemetry.metadata import merge_request_metadata_into_kwargs
from bedrock_telemetry.safe import fail_open, run_fail_open
from bedrock_telemetry.sizing import estimate_prompt_components
from bedrock_telemetry.spans import (
    apply_size_attributes,
    apply_usage_attributes,
    get_tracer,
    model_call_span,
)
from bedrock_telemetry.usage import extract_usage

_INSTRUMENTED_METHODS = frozenset(
    {
        "converse",
        "converse_stream",
        "invoke_model",
        "invoke_model_with_response_stream",
    }
)


class TelemetryBedrockRuntime:
    """Thin proxy around a ``bedrock-runtime`` boto3 client."""

    def __init__(
        self,
        client: Any,
        *,
        context: TelemetryContext | None = None,
        enabled: bool = True,
    ) -> None:
        object.__setattr__(self, "_client", client)
        object.__setattr__(self, "_context", context)
        object.__setattr__(self, "_enabled", enabled)

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._client, name)
        if not self._enabled or name not in _INSTRUMENTED_METHODS or not callable(attr):
            return attr
        return lambda *args, **kwargs: self._invoke(name, attr, *args, **kwargs)

    def __setattr__(self, name: str, value: Any) -> None:  # pragma: no cover - passthrough
        if name in {"_client", "_context", "_enabled"}:
            object.__setattr__(self, name, value)
            return
        setattr(self._client, name, value)

    def _resolve_context(self) -> TelemetryContext:
        return self._context or get_context()

    def _invoke(self, operation: str, method: Any, *args: Any, **kwargs: Any) -> Any:
        # Never mutate caller kwargs; merge metadata on a copy.
        call_kwargs = fail_open(
            kwargs,
            lambda: merge_request_metadata_into_kwargs(kwargs, self._resolve_context()),
            where="merge_request_metadata",
        )
        model_id = call_kwargs.get("modelId")
        streaming = operation.endswith("stream")

        if streaming:
            return self._invoke_streaming(operation, method, model_id, *args, **call_kwargs)
        return self._invoke_unary(operation, method, model_id, *args, **call_kwargs)

    def _invoke_unary(
        self,
        operation: str,
        method: Any,
        model_id: Any,
        *args: Any,
        **call_kwargs: Any,
    ) -> Any:
        sizes = fail_open(
            {},
            lambda: estimate_prompt_components(_body_for_sizing(operation, call_kwargs)),
            where="estimate_sizes",
        )
        with model_call_span(
            operation=operation,
            model_id=str(model_id) if model_id else None,
            streaming=False,
            context=self._resolve_context(),
        ) as span:
            apply_size_attributes(span, sizes)
            started = time.perf_counter()
            # Intentionally do not catch application/API errors — preserve behavior.
            response = method(*args, **call_kwargs)
            elapsed_ms = (time.perf_counter() - started) * 1000.0

            def _record() -> None:
                usage = extract_usage(response)
                if usage.latency_ms is None:
                    from bedrock_telemetry.usage import UsageMetrics

                    usage = UsageMetrics(
                        input_tokens=usage.input_tokens,
                        output_tokens=usage.output_tokens,
                        cache_read_tokens=usage.cache_read_tokens,
                        cache_write_tokens=usage.cache_write_tokens,
                        latency_ms=elapsed_ms,
                        success=usage.success,
                    )
                apply_usage_attributes(span, usage)

            run_fail_open(_record, where="record_unary_usage")
            return response

    def _invoke_streaming(
        self,
        operation: str,
        method: Any,
        model_id: Any,
        *args: Any,
        **call_kwargs: Any,
    ) -> Any:
        sizes = fail_open(
            {},
            lambda: estimate_prompt_components(_body_for_sizing(operation, call_kwargs)),
            where="estimate_sizes_stream",
        )
        tracer = get_tracer()
        span = fail_open(
            None,
            lambda: tracer.start_span(
                "bedrock.model_call",
                attributes={
                    "bedrock.operation": operation,
                    "bedrock.model_id": str(model_id) if model_id else None,
                    "bedrock.streaming": True,
                },
            ),
            where="start_stream_span",
        )
        if span is not None:
            from bedrock_telemetry.spans import apply_context_attributes

            run_fail_open(
                lambda: apply_context_attributes(span, self._resolve_context()),
                where="stream_context_attrs",
            )
            apply_size_attributes(span, sizes)

        # Preserve exceptions from the underlying client.
        response = method(*args, **call_kwargs)

        stream_key = "stream" if operation == "converse_stream" else "body"

        on_complete = bind_span_completion(span) if span is not None else None
        wrapped = fail_open(
            response,
            lambda: wrap_stream_response(
                response if isinstance(response, dict) else {"body": response},
                stream_key=stream_key if isinstance(response, dict) else "body",
                on_complete=on_complete,
            ),
            where="wrap_stream_response",
        )
        if not isinstance(response, dict):
            # invoke_model_with_response_stream historically returned a streaming body
            # directly in some client shapes; prefer original object if wrap failed open.
            return response if wrapped is response else wrapped.get("body", response)
        return wrapped


def instrument_bedrock_runtime(
    client: Any,
    *,
    context: TelemetryContext | None = None,
    enabled: bool = True,
) -> TelemetryBedrockRuntime:
    """Wrap an existing bedrock-runtime client with optional telemetry."""
    return TelemetryBedrockRuntime(client, context=context, enabled=enabled)


def _body_for_sizing(operation: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    if operation.startswith("converse"):
        return {
            "system": kwargs.get("system"),
            "messages": kwargs.get("messages"),
            "toolConfig": kwargs.get("toolConfig"),
        }
    # invoke_model body may be bytes/str JSON; sizing handles non-dict via estimate_chars.
    body = kwargs.get("body")
    if isinstance(body, dict):
        return body
    return {"prompt": body}
