"""Lightweight Bedrock telemetry SDK.

Optional wrappers and hooks attach sanitized ``requestMetadata`` and OpenTelemetry
spans around Bedrock model calls without changing application behavior, response
content, or retry semantics. Telemetry failures never interrupt application code.
"""

from bedrock_telemetry.context import TelemetryContext, bind_context, get_context, use_context
from bedrock_telemetry.metadata import REQUEST_METADATA_KEYS, build_request_metadata
from bedrock_telemetry.spans import (
    agent_execution_span,
    model_call_span,
    retrieval_span,
    retry_span,
    tool_call_span,
)

__all__ = [
    "REQUEST_METADATA_KEYS",
    "TelemetryContext",
    "agent_execution_span",
    "bind_context",
    "build_request_metadata",
    "get_context",
    "model_call_span",
    "retrieval_span",
    "retry_span",
    "tool_call_span",
    "use_context",
    "__version__",
]

__version__ = "0.1.0"
