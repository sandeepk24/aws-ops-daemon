"""Shared botocore catalog validation with optional soft-skip for preview services."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Protocol

LOGGER = logging.getLogger("aws_ops_daemon.aws.catalog")


class CatalogEntry(Protocol):
    service: str
    operation: str
    optional: bool


def validate_botocore_operations(
    entries: Sequence[CatalogEntry],
    *,
    catalog_name: str,
    session_factory: Callable[[], object],
    is_mutating: Callable[[str], bool] | None = None,
) -> tuple[tuple[CatalogEntry, ...], list[str]]:
    """Validate catalog entries against botocore.

    Required entries that are missing or mutating raise via returned errors list
    (caller should raise). Optional entries that are unavailable are skipped with
    a warning so preview services cannot block startup on older botocore builds.
    """
    session = session_factory()
    validated: list[CatalogEntry] = []
    errors: list[str] = []
    skipped: list[str] = []

    for entry in entries:
        if is_mutating is not None and is_mutating(entry.operation):
            msg = f"{entry.service}.{entry.operation} looks mutating and is forbidden"
            if getattr(entry, "optional", False):
                skipped.append(msg)
            else:
                errors.append(msg)
            continue
        try:
            model = session.get_service_model(entry.service)  # type: ignore[attr-defined]
        except Exception as exc:  # pragma: no cover - depends on botocore data files
            msg = f"service model unavailable for {entry.service}: {exc}"
            if getattr(entry, "optional", False):
                skipped.append(msg)
            else:
                errors.append(msg)
            continue
        if entry.operation not in model.operation_names:
            msg = f"{entry.service}.{entry.operation} is not present in botocore"
            if getattr(entry, "optional", False):
                skipped.append(msg)
            else:
                errors.append(msg)
            continue
        validated.append(entry)

    for note in skipped:
        LOGGER.warning("%s catalog soft-skip: %s", catalog_name, note)
    return tuple(validated), errors
