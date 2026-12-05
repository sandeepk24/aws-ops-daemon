"""ECS / EKS / generic runtime context helpers."""

from __future__ import annotations

import os
from typing import Mapping

from bedrock_telemetry.context import TelemetryContext, context_from_env


def detect_runtime_attributes(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return non-sensitive runtime labels for spans (no PII)."""
    env = environ or os.environ
    attrs: dict[str, str] = {}
    if env.get("ECS_CONTAINER_METADATA_URI") or env.get("ECS_CONTAINER_METADATA_URI_V4"):
        attrs["cloud.platform"] = "aws_ecs"
    if env.get("KUBERNETES_SERVICE_HOST"):
        attrs["cloud.platform"] = "aws_eks"
        if env.get("HOSTNAME"):
            attrs["k8s.pod.name"] = env["HOSTNAME"]
    if env.get("AWS_EXECUTION_ENV"):
        attrs["aws.execution_env"] = env["AWS_EXECUTION_ENV"]
    if env.get("AWS_REGION") or env.get("AWS_DEFAULT_REGION"):
        attrs["cloud.region"] = env.get("AWS_REGION") or env.get("AWS_DEFAULT_REGION") or ""
    return {k: v for k, v in attrs.items() if v}


def telemetry_context_for_runtime(
    *,
    app_id: str | None = None,
    environment: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> TelemetryContext:
    base = context_from_env(dict(environ) if environ is not None else None)
    runtime = detect_runtime_attributes(environ)
    extra = dict(base.extra)
    extra.update(runtime)
    return base.merge(app_id=app_id or base.app_id, environment=environment or base.environment, extra=extra)
