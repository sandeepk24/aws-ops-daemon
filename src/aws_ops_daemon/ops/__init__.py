"""Production ops: locking, checkpoints, budgets, reports, and orchestration."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aws_ops_daemon.ops.orchestrator import OpsOrchestrator

__all__ = ["OpsOrchestrator"]


def __getattr__(name: str):
    if name == "OpsOrchestrator":
        from aws_ops_daemon.ops.orchestrator import OpsOrchestrator as _OpsOrchestrator

        return _OpsOrchestrator
    raise AttributeError(name)
