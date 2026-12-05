"""Fail-open helpers so telemetry never interrupts application execution."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TypeVar

LOGGER = logging.getLogger("bedrock_telemetry")

T = TypeVar("T")


def fail_open(default: T, fn: Callable[[], T], *, where: str) -> T:
    """Execute ``fn`` and return ``default`` if any exception occurs."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - telemetry must never raise into apps
        LOGGER.debug("telemetry suppressed at %s: %s", where, type(exc).__name__, exc_info=False)
        return default


def run_fail_open(fn: Callable[[], None], *, where: str) -> None:
    fail_open(None, fn, where=where)
