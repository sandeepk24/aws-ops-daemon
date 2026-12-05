"""Lightweight Bedrock telemetry SDK.

Optional wrappers and hooks attach sanitized ``requestMetadata`` and OpenTelemetry
spans around Bedrock model calls without changing application behavior, response
content, or retry semantics. Telemetry failures never interrupt application code.
"""

__all__ = ["__version__"]

__version__ = "0.1.0"
