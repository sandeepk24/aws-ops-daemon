"""Configurable collection frequency helpers for cron/Bamboo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from aws_ops_daemon.config.models import AppConfig, LensCollectionFrequencies
from aws_ops_daemon.ops.checkpoints import CheckpointStore, CollectionCheckpoint

ALL_LENSES = (
    "inventory",
    "bedrock_finops",
    "latency_analysis",
    "prompt_analytics",
    "rag_optimization",
    "storage_optimization",
    "agentops",
)


def frequency_hours(frequencies: LensCollectionFrequencies, lens: str) -> int:
    mapping = {
        "inventory": frequencies.inventory,
        "bedrock_finops": frequencies.bedrock_finops,
        "latency_analysis": frequencies.latency_analysis,
        "prompt_analytics": frequencies.prompt_analytics,
        "rag_optimization": frequencies.rag_optimization,
        "storage_optimization": frequencies.storage_optimization,
        "agentops": frequencies.agentops,
    }
    if lens not in mapping:
        raise ValueError(f"unknown lens for frequency: {lens}")
    return mapping[lens]


def is_due(
    checkpoint: CollectionCheckpoint,
    *,
    min_hours: int,
    now: datetime | None = None,
) -> bool:
    stamp = now or datetime.now(UTC)
    if checkpoint.last_success_end is None:
        return True
    last = checkpoint.last_success_end
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    return stamp - last >= timedelta(hours=min_hours)


def due_lenses(
    config: AppConfig,
    store: CheckpointStore,
    *,
    account_id: str,
    region: str,
    lenses: list[str] | None = None,
    now: datetime | None = None,
) -> list[str]:
    selected = lenses or list(ALL_LENSES)
    due: list[str] = []
    for lens in selected:
        hours = frequency_hours(config.ops.frequencies, lens)
        cp = store.load(lens, account_id, region)
        if is_due(cp, min_hours=hours, now=now):
            due.append(lens)
    return due
