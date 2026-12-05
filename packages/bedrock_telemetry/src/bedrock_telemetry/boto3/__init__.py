"""Optional Boto3 Bedrock client wrappers."""

from bedrock_telemetry.boto3.client import TelemetryBedrockRuntime, instrument_bedrock_runtime

__all__ = ["TelemetryBedrockRuntime", "instrument_bedrock_runtime"]
