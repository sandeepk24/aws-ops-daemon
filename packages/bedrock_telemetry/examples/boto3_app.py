"""Generic Boto3 Bedrock application integration example."""

from __future__ import annotations

import boto3

from bedrock_telemetry import TelemetryContext, use_context
from bedrock_telemetry.boto3 import instrument_bedrock_runtime


def main() -> None:
    raw = boto3.client("bedrock-runtime")
    client = instrument_bedrock_runtime(raw)

    with use_context(
        TelemetryContext(
            app_id="orders-api",
            environment="prod",
            tenant_id="tenant-42",
            user_id="uid:pseudo-or-raw-email-will-be-hashed",
            session_id="sess-123",
            prompt_template_id="order-summary",
            prompt_version="v2",
        )
    ):
        # Streaming and non-streaming both supported; response payloads unchanged.
        response = client.converse(
            modelId="anthropic.claude-3-haiku-20240307-v1:0",
            messages=[{"role": "user", "content": [{"text": "Summarize order 123"}]}],
        )
        print(response.get("usage"))


if __name__ == "__main__":
    main()
