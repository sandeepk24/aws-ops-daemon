"""Runtime guards for sensitive operations."""

from aws_ops_daemon.config.models import AppConfig


def ensure_read_only(config: AppConfig) -> None:
    """Require read-only mode to remain enabled."""
    if not config.app.read_only:
        msg = "read-only mode is disabled; this operation requires explicit write-safe handling"
        raise PermissionError(msg)


def ensure_llm_invocations_allowed(config: AppConfig) -> None:
    """Require explicit LLM invocation enablement before model calls."""
    if not config.app.allow_llm_invocations:
        msg = "LLM invocations are disabled; set allow_llm_invocations to true explicitly"
        raise PermissionError(msg)
