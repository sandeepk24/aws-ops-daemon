"""Framework-compatible telemetry hooks."""

from bedrock_telemetry.hooks.agentcore import (
    instrument_agentcore_bedrock_client,
    wrap_agentcore_handler,
    wrap_retrieval,
    wrap_tool,
)
from bedrock_telemetry.hooks.fastapi import bedrock_telemetry_middleware, context_from_request_headers
from bedrock_telemetry.hooks.runtime import detect_runtime_attributes, telemetry_context_for_runtime
from bedrock_telemetry.hooks.strands import instrument_strands_agent, wrap_model_invoke, wrap_tool_call

__all__ = [
    "bedrock_telemetry_middleware",
    "context_from_request_headers",
    "detect_runtime_attributes",
    "instrument_agentcore_bedrock_client",
    "instrument_strands_agent",
    "telemetry_context_for_runtime",
    "wrap_agentcore_handler",
    "wrap_model_invoke",
    "wrap_retrieval",
    "wrap_tool",
    "wrap_tool_call",
]
