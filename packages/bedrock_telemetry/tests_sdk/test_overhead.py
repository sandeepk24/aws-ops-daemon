"""Measure instrumentation overhead for Bedrock telemetry wrappers."""

from __future__ import annotations

import time
from typing import Any

from bedrock_telemetry.boto3 import instrument_bedrock_runtime
from bedrock_telemetry.context import TelemetryContext


class _FastClient:
    def converse(self, **kwargs: Any) -> dict[str, Any]:
        return {
            "usage": {"inputTokens": 1, "outputTokens": 1},
            "ResponseMetadata": {"HTTPStatusCode": 200, "HTTPHeaders": {}},
        }


def _bench(fn, rounds: int = 300) -> float:
    started = time.perf_counter()
    for _ in range(rounds):
        fn()
    return (time.perf_counter() - started) / rounds * 1_000_000.0  # microseconds


def test_instrumentation_overhead_is_small() -> None:
    raw = _FastClient()
    wrapped = instrument_bedrock_runtime(
        _FastClient(),
        context=TelemetryContext(app_id="overhead", environment="test", user_id="uid:1"),
    )

    raw_us = _bench(lambda: raw.converse(modelId="m", messages=[]))
    wrapped_us = _bench(lambda: wrapped.converse(modelId="m", messages=[]))
    delta_us = wrapped_us - raw_us

    # Soft bound: instrumentation should stay well under 2ms/call on a typical laptop.
    assert delta_us < 2_000.0
    # Publish a measurable sample into assertion message for CI logs.
    assert wrapped_us >= 0.0, f"raw={raw_us:.1f}us wrapped={wrapped_us:.1f}us delta={delta_us:.1f}us"
