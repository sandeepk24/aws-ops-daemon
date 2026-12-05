"""Process/request-scoped telemetry context for Bedrock applications."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import asdict, dataclass, field
from typing import Any, Iterator

from bedrock_telemetry.sanitize import pseudonymize_user_id, sanitize_metadata_value


@dataclass(frozen=True)
class TelemetryContext:
    """Correlation fields attached to Bedrock requestMetadata and OTel spans."""

    app_id: str | None = None
    environment: str | None = None
    agent_id: str | None = None
    tenant_id: str | None = None
    user_id: str | None = None  # must be pseudonymous; sanitizer enforces this
    session_id: str | None = None
    trace_id: str | None = None
    prompt_template_id: str | None = None
    prompt_version: str | None = None
    extra: dict[str, str] = field(default_factory=dict)

    def sanitized(self) -> "TelemetryContext":
        extra = {
            key: value
            for key, value in (
                (k, sanitize_metadata_value(v)) for k, v in self.extra.items()
            )
            if value is not None
        }
        return TelemetryContext(
            app_id=sanitize_metadata_value(self.app_id),
            environment=sanitize_metadata_value(self.environment),
            agent_id=sanitize_metadata_value(self.agent_id),
            tenant_id=sanitize_metadata_value(self.tenant_id),
            user_id=pseudonymize_user_id(self.user_id),
            session_id=sanitize_metadata_value(self.session_id),
            trace_id=sanitize_metadata_value(self.trace_id),
            prompt_template_id=sanitize_metadata_value(self.prompt_template_id),
            prompt_version=sanitize_metadata_value(self.prompt_version),
            extra=extra,
        )

    def merge(self, **overrides: Any) -> "TelemetryContext":
        data = asdict(self)
        extra = dict(data.pop("extra") or {})
        incoming_extra = overrides.pop("extra", None)
        if isinstance(incoming_extra, dict):
            extra.update({str(k): str(v) for k, v in incoming_extra.items()})
        for key, value in overrides.items():
            if key in data:
                data[key] = value
        return TelemetryContext(**data, extra=extra).sanitized()


_CONTEXT: ContextVar[TelemetryContext] = ContextVar(
    "bedrock_telemetry_context",
    default=TelemetryContext(),
)


def get_context() -> TelemetryContext:
    return _CONTEXT.get().sanitized()


def bind_context(context: TelemetryContext) -> Token[TelemetryContext]:
    return _CONTEXT.set(context.sanitized())


def reset_context(token: Token[TelemetryContext]) -> None:
    _CONTEXT.reset(token)


@contextmanager
def use_context(context: TelemetryContext) -> Iterator[TelemetryContext]:
    token = bind_context(context)
    try:
        yield get_context()
    finally:
        reset_context(token)


def context_from_env(environ: dict[str, str] | None = None) -> TelemetryContext:
    """Build defaults from common ECS/EKS/runtime environment variables."""
    import os

    env = environ if environ is not None else os.environ
    return TelemetryContext(
        app_id=env.get("BEDROCK_TELEMETRY_APP_ID") or env.get("APP_ID"),
        environment=env.get("BEDROCK_TELEMETRY_ENVIRONMENT")
        or env.get("ENVIRONMENT")
        or env.get("APP_ENV"),
        agent_id=env.get("BEDROCK_TELEMETRY_AGENT_ID") or env.get("AGENT_ID"),
        tenant_id=env.get("BEDROCK_TELEMETRY_TENANT_ID") or env.get("TENANT_ID"),
        session_id=env.get("BEDROCK_TELEMETRY_SESSION_ID"),
        trace_id=env.get("BEDROCK_TELEMETRY_TRACE_ID") or env.get("OTEL_TRACE_ID"),
        prompt_template_id=env.get("BEDROCK_TELEMETRY_PROMPT_TEMPLATE_ID"),
        prompt_version=env.get("BEDROCK_TELEMETRY_PROMPT_VERSION"),
    ).sanitized()
