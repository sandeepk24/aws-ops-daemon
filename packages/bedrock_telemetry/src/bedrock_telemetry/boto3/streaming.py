"""Streaming response wrappers that observe events without altering payloads."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any, Callable

from bedrock_telemetry.safe import run_fail_open
from bedrock_telemetry.spans import apply_usage_attributes
from bedrock_telemetry.usage import UsageMetrics, extract_usage_from_stream_events


class ObservingEventStream:
    """Proxy an event iterable, forwarding each event unchanged.

    Collects events only for telemetry extraction after iteration completes.
    """

    def __init__(
        self,
        events: Any,
        *,
        on_complete: Callable[[UsageMetrics, float], None] | None = None,
    ) -> None:
        self._events = events
        self._on_complete = on_complete
        self._collected: list[Any] = []
        self._started = time.perf_counter()
        self._finished = False

    def __iter__(self) -> Iterator[Any]:
        try:
            for event in self._events:
                self._collected.append(event)
                yield event
        finally:
            self._finish()

    def __next__(self) -> Any:  # pragma: no cover - iterator protocol convenience
        return next(iter(self))

    def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        elapsed_ms = (time.perf_counter() - self._started) * 1000.0

        def _complete() -> None:
            usage = extract_usage_from_stream_events(self._collected)
            if usage.latency_ms is None:
                usage = UsageMetrics(
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cache_read_tokens=usage.cache_read_tokens,
                    cache_write_tokens=usage.cache_write_tokens,
                    latency_ms=elapsed_ms,
                    success=usage.success,
                )
            if self._on_complete is not None:
                self._on_complete(usage, elapsed_ms)

        run_fail_open(_complete, where="stream_complete")


def wrap_stream_response(
    response: dict[str, Any],
    *,
    stream_key: str,
    on_complete: Callable[[UsageMetrics, float], None] | None = None,
) -> dict[str, Any]:
    """Return a shallow-copied response whose event stream is observed.

    Original event objects are yielded unchanged.
    """
    if stream_key not in response:
        return response
    copied = dict(response)
    copied[stream_key] = ObservingEventStream(response[stream_key], on_complete=on_complete)
    return copied


def bind_span_completion(span: Any) -> Callable[[UsageMetrics, float], None]:
    def _on_complete(usage: UsageMetrics, elapsed_ms: float) -> None:
        apply_usage_attributes(span, usage)
        if usage.latency_ms is None:
            run_fail_open(
                lambda: span.set_attribute("bedrock.latency_ms", elapsed_ms),
                where="stream_latency_attr",
            )
        run_fail_open(span.end, where="end_stream_span")

    return _on_complete
