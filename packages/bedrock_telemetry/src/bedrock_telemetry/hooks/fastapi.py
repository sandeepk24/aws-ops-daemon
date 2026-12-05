"""FastAPI middleware / dependency helpers for Bedrock telemetry context."""

from __future__ import annotations

from typing import Any, Callable

from bedrock_telemetry.context import TelemetryContext, bind_context, reset_context
from bedrock_telemetry.hooks.runtime import telemetry_context_for_runtime
from bedrock_telemetry.safe import fail_open, run_fail_open
from bedrock_telemetry.sanitize import pseudonymize_user_id, sanitize_metadata_value


def context_from_request_headers(
    headers: Any,
    *,
    base: TelemetryContext | None = None,
) -> TelemetryContext:
    """Derive sanitized context from request headers.

    Only well-known, non-PII headers are accepted. ``X-User-Id`` values are
    pseudonymized. Authorization / cookie headers are ignored.
    """
    def _get(name: str) -> str | None:
        try:
            value = headers.get(name) if hasattr(headers, "get") else None
        except Exception:  # noqa: BLE001
            return None
        return sanitize_metadata_value(value) if value is not None else None

    root = base or telemetry_context_for_runtime()
    user_header = None
    try:
        user_header = headers.get("x-user-id") if hasattr(headers, "get") else None
    except Exception:  # noqa: BLE001
        user_header = None
    return root.merge(
        app_id=_get("x-app-id") or root.app_id,
        environment=_get("x-environment") or root.environment,
        agent_id=_get("x-agent-id") or root.agent_id,
        tenant_id=_get("x-tenant-id") or root.tenant_id,
        user_id=pseudonymize_user_id(user_header) if user_header else root.user_id,
        session_id=_get("x-session-id") or root.session_id,
        trace_id=_get("x-trace-id") or root.trace_id,
        prompt_template_id=_get("x-prompt-template-id") or root.prompt_template_id,
        prompt_version=_get("x-prompt-version") or root.prompt_version,
    )


def bedrock_telemetry_middleware(app: Any) -> Any:
    """Register a FastAPI/Starlette middleware that binds request-scoped context.

    If FastAPI/Starlette is unavailable, returns ``app`` unchanged.
    """

    def _install() -> Any:
        from starlette.middleware.base import BaseHTTPMiddleware
        from starlette.requests import Request
        from starlette.responses import Response

        class _Middleware(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next: Callable[[Request], Any]) -> Response:
                token = None

                def _bind() -> None:
                    nonlocal token
                    ctx = context_from_request_headers(request.headers)
                    token = bind_context(ctx)

                run_fail_open(_bind, where="fastapi_bind_context")
                try:
                    return await call_next(request)
                finally:
                    if token is not None:
                        run_fail_open(lambda: reset_context(token), where="fastapi_reset_context")

        app.add_middleware(_Middleware)
        return app

    return fail_open(app, _install, where="fastapi_middleware_install")
