from typing import Any

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from bedrock_telemetry.boto3 import instrument_bedrock_runtime
from bedrock_telemetry.context import TelemetryContext


class FakeBedrockRuntime:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.retry_config = {"mode": "standard"}

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("converse", dict(kwargs)))
        return {
            "output": {"message": {"role": "assistant", "content": [{"text": "hi"}]}},
            "usage": {"inputTokens": 11, "outputTokens": 3, "cacheReadInputTokens": 2},
            "ResponseMetadata": {"HTTPStatusCode": 200, "HTTPHeaders": {}},
        }

    def converse_stream(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("converse_stream", dict(kwargs)))

        def _events():
            yield {"contentBlockDelta": {"delta": {"text": "hi"}}}
            yield {
                "metadata": {
                    "usage": {"inputTokens": 5, "outputTokens": 1},
                    "metrics": {"latencyMs": 12},
                }
            }

        return {"stream": _events()}

    def invoke_model(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("invoke_model", dict(kwargs)))
        return {"body": b"{}", "ResponseMetadata": {"HTTPStatusCode": 200, "HTTPHeaders": {}}}


def test_unary_converse_injects_metadata_and_preserves_response(
    span_exporter: InMemorySpanExporter,
) -> None:
    fake = FakeBedrockRuntime()
    client = instrument_bedrock_runtime(
        fake,
        context=TelemetryContext(app_id="app", environment="dev", user_id="uid:1"),
    )
    response = client.converse(
        modelId="anthropic.claude-3-haiku-20240307-v1:0",
        messages=[{"role": "user", "content": [{"text": "hi"}]}],
        requestMetadata={"feature_flag": "beta"},
    )
    assert response["usage"]["inputTokens"] == 11
    assert fake.calls[0][0] == "converse"
    metadata = fake.calls[0][1]["requestMetadata"]
    assert metadata["app_id"] == "app"
    assert metadata["feature_flag"] == "beta"
    assert metadata["user_id"] == "uid:1"
    # original retry-related attribute remains accessible through proxy
    assert client.retry_config == {"mode": "standard"}
    spans = span_exporter.get_finished_spans()
    assert any(span.name == "bedrock.model_call" for span in spans)
    model_span = next(span for span in spans if span.name == "bedrock.model_call")
    assert model_span.attributes["bedrock.tokens.input"] == 11
    assert model_span.attributes["bedrock.tokens.cache_read"] == 2


def test_streaming_preserves_events_and_records_usage(
    span_exporter: InMemorySpanExporter,
) -> None:
    fake = FakeBedrockRuntime()
    client = instrument_bedrock_runtime(fake, context=TelemetryContext(app_id="stream-app"))
    response = client.converse_stream(modelId="anthropic.claude-3-haiku-20240307-v1:0", messages=[])
    events = list(response["stream"])
    assert events[0]["contentBlockDelta"]["delta"]["text"] == "hi"
    spans = span_exporter.get_finished_spans()
    assert any(span.name == "bedrock.model_call" for span in spans)


def test_telemetry_failure_does_not_break_invoke(monkeypatch) -> None:  # noqa: ANN001
    fake = FakeBedrockRuntime()
    client = instrument_bedrock_runtime(fake, context=TelemetryContext(app_id="app"))

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("telemetry down")

    monkeypatch.setattr(
        "bedrock_telemetry.boto3.client.merge_request_metadata_into_kwargs",
        _boom,
    )
    monkeypatch.setattr(
        "bedrock_telemetry.boto3.client.estimate_prompt_components",
        _boom,
    )
    response = client.converse(modelId="m", messages=[])
    assert response["usage"]["inputTokens"] == 11
    # Call still reached the underlying client even when telemetry helpers failed.
    assert fake.calls[-1][0] == "converse"
