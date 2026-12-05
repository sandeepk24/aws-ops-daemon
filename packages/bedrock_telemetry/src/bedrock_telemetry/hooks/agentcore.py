"""Optional AgentCore-compatible telemetry hooks."""

from __future__ import annotations

from typing import Any, Callable

from bedrock_telemetry.boto3.client import instrument_bedrock_runtime
from bedrock_telemetry.context import TelemetryContext, get_context, use_context
from bedrock_telemetry.safe import fail_open
from bedrock_telemetry.spans import agent_execution_span, retrieval_span, tool_call_span


def wrap_agentcore_handler(
    handler: Callable[..., Any],
    *,
    context: TelemetryContext | None = None,
) -> Callable[..., Any]:
    """Wrap an AgentCore entrypoint/handler with an agent execution span."""

    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        ctx = context or get_context()
        with use_context(ctx):
            with agent_execution_span(agent_id=ctx.agent_id, **{"bedrock.runtime": "agentcore"}):
                return handler(*args, **kwargs)

    return _wrapped


def wrap_retrieval(retrieve_fn: Callable[..., Any], *, name: str = "agentcore.retrieval") -> Callable[..., Any]:
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        with retrieval_span(name):
            return retrieve_fn(*args, **kwargs)

    return _wrapped


def wrap_tool(tool_fn: Callable[..., Any], *, tool_name: str) -> Callable[..., Any]:
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        with tool_call_span(tool_name):
            return tool_fn(*args, **kwargs)

    return _wrapped


def instrument_agentcore_bedrock_client(
    client: Any,
    *,
    context: TelemetryContext | None = None,
) -> Any:
    """Instrument a bedrock-runtime client used inside an AgentCore runtime."""
    return fail_open(
        client,
        lambda: instrument_bedrock_runtime(client, context=context or get_context()),
        where="instrument_agentcore_bedrock_client",
    )
