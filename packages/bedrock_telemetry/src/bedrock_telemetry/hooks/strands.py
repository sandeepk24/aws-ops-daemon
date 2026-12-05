"""Optional Strands Agents-compatible telemetry hooks.

Strands is an optional dependency. Hooks are duck-typed so importing this module
does not require Strands to be installed.
"""

from __future__ import annotations

from typing import Any, Callable

from bedrock_telemetry.context import TelemetryContext, get_context, use_context
from bedrock_telemetry.safe import fail_open, run_fail_open
from bedrock_telemetry.spans import agent_execution_span, model_call_span, tool_call_span


def wrap_model_invoke(
    invoke_fn: Callable[..., Any],
    *,
    context: TelemetryContext | None = None,
    operation: str = "strands.model_invoke",
) -> Callable[..., Any]:
    """Wrap a Strands-style model invoke callable with a model span.

    Does not alter arguments or return values. Exceptions propagate unchanged.
    """

    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        ctx = context or get_context()
        model_id = kwargs.get("model_id") or kwargs.get("modelId")
        with model_call_span(operation=operation, model_id=str(model_id) if model_id else None, context=ctx):
            return invoke_fn(*args, **kwargs)

    return _wrapped


def wrap_tool_call(
    tool_fn: Callable[..., Any],
    *,
    tool_name: str,
) -> Callable[..., Any]:
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        with tool_call_span(tool_name):
            return tool_fn(*args, **kwargs)

    return _wrapped


def instrument_strands_agent(
    agent: Any,
    *,
    context: TelemetryContext | None = None,
) -> Any:
    """Best-effort instrumentation of a Strands-like agent object.

    Looks for common callable attributes (``__call__``, ``run``, ``invoke``,
    ``invoke_model``) and wraps them. Unknown shapes are returned unchanged.
    """
    ctx = context or get_context()

    def _instrument() -> Any:
        for attr in ("invoke_model", "call_model", "model_invoke"):
            if hasattr(agent, attr) and callable(getattr(agent, attr)):
                original = getattr(agent, attr)
                setattr(agent, attr, wrap_model_invoke(original, context=ctx))
        for attr in ("run", "invoke", "__call__"):
            if not hasattr(agent, attr) or not callable(getattr(agent, attr)):
                continue
            original = getattr(agent, attr)

            def _make(fn: Callable[..., Any]) -> Callable[..., Any]:
                def _wrapped(*args: Any, **kwargs: Any) -> Any:
                    with use_context(ctx):
                        with agent_execution_span(agent_id=ctx.agent_id):
                            return fn(*args, **kwargs)

                return _wrapped

            try:
                setattr(agent, attr, _make(original))
            except Exception:  # noqa: BLE001
                # Some objects may not allow setattr for dunder methods.
                run_fail_open(lambda: None, where=f"strands_skip_{attr}")
        return agent

    return fail_open(agent, _instrument, where="instrument_strands_agent")
