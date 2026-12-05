"""OpenTelemetry span helpers for Bedrock telemetry."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from opentelemetry import trace
from opentelemetry.trace import Span, SpanKind, Status, StatusCode

from bedrock_telemetry.context import TelemetryContext, get_context
from bedrock_telemetry.safe import fail_open, run_fail_open
from bedrock_telemetry.usage import UsageMetrics

TRACER_NAME = "bedrock_telemetry"
SPAN_MODEL = "bedrock.model_call"
SPAN_RETRIEVAL = "bedrock.retrieval"
SPAN_TOOL = "bedrock.tool_call"
SPAN_RETRY = "bedrock.retry"
SPAN_AGENT = "bedrock.agent_execution"


def get_tracer(name: str = TRACER_NAME) -> trace.Tracer:
    return fail_open(trace.NoOpTracer(), lambda: trace.get_tracer(name), where="get_tracer")


def _set_attr(span: Span, key: str, value: Any) -> None:
    if value is None:
        return
    run_fail_open(lambda: span.set_attribute(key, value), where=f"set_attribute:{key}")


def apply_context_attributes(span: Span, context: TelemetryContext | None = None) -> None:
    ctx = context or get_context()
    mapping = {
        "bedrock.telemetry.app_id": ctx.app_id,
        "bedrock.telemetry.environment": ctx.environment,
        "bedrock.telemetry.agent_id": ctx.agent_id,
        "bedrock.telemetry.tenant_id": ctx.tenant_id,
        "bedrock.telemetry.user_id": ctx.user_id,
        "bedrock.telemetry.session_id": ctx.session_id,
        "bedrock.telemetry.trace_id": ctx.trace_id,
        "bedrock.telemetry.prompt_template_id": ctx.prompt_template_id,
        "bedrock.telemetry.prompt_version": ctx.prompt_version,
    }
    for key, value in mapping.items():
        _set_attr(span, key, value)
    for key, value in ctx.extra.items():
        _set_attr(span, f"bedrock.telemetry.extra.{key}", value)


def apply_usage_attributes(span: Span, usage: UsageMetrics) -> None:
    _set_attr(span, "bedrock.tokens.input", usage.input_tokens)
    _set_attr(span, "bedrock.tokens.output", usage.output_tokens)
    _set_attr(span, "bedrock.tokens.cache_read", usage.cache_read_tokens)
    _set_attr(span, "bedrock.tokens.cache_write", usage.cache_write_tokens)
    _set_attr(span, "bedrock.latency_ms", usage.latency_ms)
    if usage.success is not None:
        _set_attr(span, "bedrock.success", usage.success)
        if usage.success:
            run_fail_open(lambda: span.set_status(Status(StatusCode.OK)), where="span_ok")
        else:
            run_fail_open(
                lambda: span.set_status(Status(StatusCode.ERROR, "bedrock call failed")),
                where="span_error",
            )


def apply_size_attributes(span: Span, sizes: dict[str, int]) -> None:
    for key, value in sizes.items():
        _set_attr(span, f"bedrock.prompt.{key}", value)


@contextmanager
def start_span(
    name: str,
    *,
    kind: SpanKind = SpanKind.CLIENT,
    attributes: dict[str, Any] | None = None,
    context: TelemetryContext | None = None,
) -> Iterator[Span]:
    """Start an OTel span; yields a no-op span if tracer setup fails."""

    class _Noop:
        def set_attribute(self, *args: Any, **kwargs: Any) -> None:
            return None

        def set_status(self, *args: Any, **kwargs: Any) -> None:
            return None

        def record_exception(self, *args: Any, **kwargs: Any) -> None:
            return None

        def is_recording(self) -> bool:
            return False

    noop = _Noop()  # type: ignore[assignment]
    tracer = get_tracer()
    try:
        with tracer.start_as_current_span(name, kind=kind) as span:
            apply_context_attributes(span, context)
            for key, value in (attributes or {}).items():
                _set_attr(span, key, value)
            yield span
    except Exception:  # noqa: BLE001
        yield noop  # type: ignore[misc]


@contextmanager
def model_call_span(
    *,
    operation: str,
    model_id: str | None = None,
    streaming: bool = False,
    context: TelemetryContext | None = None,
    attributes: dict[str, Any] | None = None,
) -> Iterator[Span]:
    attrs = {
        "bedrock.operation": operation,
        "bedrock.model_id": model_id,
        "bedrock.streaming": streaming,
        **(attributes or {}),
    }
    with start_span(SPAN_MODEL, attributes=attrs, context=context) as span:
        yield span


@contextmanager
def retrieval_span(name: str = SPAN_RETRIEVAL, **attributes: Any) -> Iterator[Span]:
    with start_span(name, attributes=attributes) as span:
        yield span


@contextmanager
def tool_call_span(tool_name: str, **attributes: Any) -> Iterator[Span]:
    attrs = {"bedrock.tool_name": tool_name, **attributes}
    with start_span(SPAN_TOOL, attributes=attrs) as span:
        yield span


@contextmanager
def retry_span(attempt: int, **attributes: Any) -> Iterator[Span]:
    attrs = {"bedrock.retry.attempt": attempt, **attributes}
    with start_span(SPAN_RETRY, attributes=attrs) as span:
        yield span


@contextmanager
def agent_execution_span(agent_id: str | None = None, **attributes: Any) -> Iterator[Span]:
    attrs = {"bedrock.agent_id": agent_id, **attributes}
    with start_span(SPAN_AGENT, kind=SpanKind.INTERNAL, attributes=attrs) as span:
        yield span
