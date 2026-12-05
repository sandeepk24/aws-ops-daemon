"""Lightweight Bedrock telemetry SDK.

Optional wrappers and hooks attach sanitized ``requestMetadata`` and OpenTelemetry
spans around Bedrock model calls without changing application behavior, response
content, or retry semantics. Telemetry failures never interrupt application code.
"""

from bedrock_telemetry.context import TelemetryContext, bind_context, get_context, use_context
from bedrock_telemetry.metadata import REQUEST_METADATA_KEYS, build_request_metadata

__all__ = [
    "REQUEST_METADATA_KEYS",
    "TelemetryContext",
    "bind_context",
    "build_request_metadata",
    "get_context",
    "use_context",
    "__version__",
]

__version__ = "0.1.0"
