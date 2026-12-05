"""Helpers to build recommendation engine contexts from lens metric maps."""

from __future__ import annotations

from aws_ops_daemon.recommendations.engine.schema import RecommendationContext


def build_context(
    *,
    metrics: dict[str, float] | None = None,
    labels: dict[str, str] | None = None,
    account_id: str | None = None,
    environment: str | None = None,
    measurement_period: str | None = None,
    lens_summaries: dict[str, str] | None = None,
) -> RecommendationContext:
    return RecommendationContext(
        account_id=account_id,
        environment=environment,
        measurement_period=measurement_period,
        metrics=dict(metrics or {}),
        labels=dict(labels or {}),
        lens_summaries=dict(lens_summaries or {}),
    )


def merge_lens_metrics(*metric_maps: dict[str, float] | None) -> dict[str, float]:
    """Merge lens metric dictionaries; later maps override earlier keys."""
    merged: dict[str, float] = {}
    for mapping in metric_maps:
        if not mapping:
            continue
        for key, value in mapping.items():
            if isinstance(value, (int, float)):
                merged[key] = float(value)
    return merged
