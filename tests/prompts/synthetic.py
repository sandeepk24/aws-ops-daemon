"""Synthetic Bedrock invocation-log fixtures for automated tests."""

from __future__ import annotations

from typing import Any


def converse_event(
    *,
    request_id: str = "req-1",
    model_id: str = "anthropic.claude-3-haiku-20240307-v1:0",
    principal_arn: str = "arn:aws:sts::111122223333:assumed-role/AppRole/session-alice",
    application: str = "checkout",
    system: str = "You are a helpful assistant.",
    user_text: str = "Hello",
    history: list[dict[str, Any]] | None = None,
    tools: list[dict[str, Any]] | None = None,
    input_tokens: int = 100,
    output_tokens: int = 50,
    latency_ms: int = 200,
    cache_read: int = 0,
    cache_write: int = 0,
    session_id: str | None = None,
    prompt_template_id: str | None = None,
) -> dict[str, Any]:
    messages = list(history or [])
    messages.append({"role": "user", "content": [{"text": user_text}]})
    body: dict[str, Any] = {
        "system": [{"text": system}],
        "messages": messages,
    }
    if tools is not None:
        body["toolConfig"] = {"tools": tools}
    metadata: dict[str, str] = {"Application": application}
    if session_id:
        metadata["session_id"] = session_id
    if prompt_template_id:
        metadata["prompt_template_id"] = prompt_template_id
    return {
        "schemaType": "ModelInvocationLog",
        "schemaVersion": "1.0",
        "timestamp": "2026-12-05T12:00:00Z",
        "accountId": "111122223333",
        "region": "us-east-1",
        "requestId": request_id,
        "operation": "Converse",
        "modelId": model_id,
        "identity": {"arn": principal_arn},
        "requestMetadata": metadata,
        "input": {"inputTokenCount": input_tokens, "inputBodyJson": body},
        "output": {
            "outputTokenCount": output_tokens,
            "latencyMs": latency_ms,
            "outputBodyJson": {
                "output": {"message": {"role": "assistant", "content": [{"text": "Hi"}]}},
                "usage": {
                    "inputTokens": input_tokens,
                    "outputTokens": output_tokens,
                    "cacheReadInputTokens": cache_read,
                    "cacheWriteInputTokens": cache_write,
                },
            },
        },
    }


def invoke_model_anthropic_event(
    *,
    request_id: str = "req-invoke-1",
    prompt: str = "Summarize this",
) -> dict[str, Any]:
    return {
        "timestamp": "2026-12-05T12:05:00Z",
        "accountId": "111122223333",
        "region": "us-east-1",
        "requestId": request_id,
        "operation": "InvokeModel",
        "modelId": "anthropic.claude-3-sonnet-20240229-v1:0",
        "identity": {"arn": "arn:aws:iam::111122223333:user/analyst"},
        "requestMetadata": {"Application": "research"},
        "input": {
            "inputTokenCount": 80,
            "inputBodyJson": {
                "messages": [{"role": "user", "content": prompt}],
                "system": "Be concise",
            },
        },
        "output": {
            "outputTokenCount": 20,
            "outputBodyJson": {
                "content": [{"type": "text", "text": "Summary"}],
                "usage": {"input_tokens": 80, "output_tokens": 20},
            },
        },
    }


def invoke_model_titan_event(*, request_id: str = "req-titan-1") -> dict[str, Any]:
    return {
        "timestamp": "2026-12-05T12:10:00Z",
        "accountId": "111122223333",
        "region": "us-east-1",
        "requestId": request_id,
        "operation": "InvokeModelWithResponseStream",
        "modelId": "amazon.titan-text-express-v1",
        "identity": {"arn": "arn:aws:iam::111122223333:role/BatchRole"},
        "input": {"inputBodyJson": {"inputText": "Write a poem"}},
        "output": {"outputBodyJson": {"results": [{"outputText": "Roses", "tokenCount": 5}]}},
    }
