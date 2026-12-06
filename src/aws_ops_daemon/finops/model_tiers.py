"""Model inference-tier classification for spend-share analytics.

Tier labels are config-driven substring matches against model ids. They do not
invent AWS prices — they only classify measured or estimated spend rows.
"""

from __future__ import annotations

from collections import defaultdict
from enum import StrEnum
from typing import Iterable

from aws_ops_daemon.config.models import FinOpsSettings
from aws_ops_daemon.finops.models import CostBasis, CostCategory, CostLineItem


class ModelTier(StrEnum):
    PREMIUM = "premium"
    STANDARD = "standard"
    UNKNOWN = "unknown"


_MODEL_SPEND_CATEGORIES = {
    CostCategory.INFERENCE,
    CostCategory.EMBEDDING,
    CostCategory.RERANKING,
}


def classify_model_tier(model_id: str | None, settings: FinOpsSettings) -> ModelTier:
    if not model_id:
        return ModelTier.UNKNOWN
    lowered = model_id.lower()
    for needle in settings.premium_model_id_substrings:
        if needle.lower() in lowered:
            return ModelTier.PREMIUM
    for needle in settings.standard_model_id_substrings:
        if needle.lower() in lowered:
            return ModelTier.STANDARD
    return ModelTier.UNKNOWN


def model_spend_metrics(items: Iterable[CostLineItem], settings: FinOpsSettings) -> dict[str, float]:
    """Publish premium share and model spend totals for recommendation rules."""
    material = list(items)
    by_model: dict[str, float] = defaultdict(float)
    by_tier: dict[str, float] = defaultdict(float)
    actual_only = 0.0
    invocation_qty = 0.0
    for item in material:
        if item.category not in _MODEL_SPEND_CATEGORIES or not item.model:
            continue
        if item.basis in {CostBasis.ACTUAL, CostBasis.ALLOCATED}:
            actual_only += item.amount_usd
            by_model[item.model] += item.amount_usd
            by_tier[classify_model_tier(item.model, settings).value] += item.amount_usd
            if item.usage_quantity is not None:
                invocation_qty += float(item.usage_quantity)
        elif item.basis == CostBasis.ESTIMATED:
            # Estimates contribute to estimated_model_spend_usd only.
            by_model[item.model] += item.amount_usd
            by_tier[classify_model_tier(item.model, settings).value] += item.amount_usd

    total = sum(by_model.values())
    premium = by_tier.get(ModelTier.PREMIUM.value, 0.0)
    metrics: dict[str, float] = {
        "estimated_model_spend_usd": total,
        "actual_model_spend_usd": actual_only,
        "premium_model_spend_usd": premium,
        "premium_model_spend_share": (premium / total) if total > 0 else 0.0,
        "model_invocation_count": invocation_qty,
        "attributed_model_count": float(len(by_model)),
    }
    if by_model:
        _top_model, top_amount = max(by_model.items(), key=lambda kv: kv[1])
        metrics["top_model_spend_usd"] = top_amount
        metrics["top_model_id_len"] = float(len(_top_model))
    return metrics


def top_model_id(items: Iterable[CostLineItem]) -> str | None:
    by_model: dict[str, float] = defaultdict(float)
    for item in items:
        if item.basis not in {CostBasis.ACTUAL, CostBasis.ALLOCATED, CostBasis.ESTIMATED}:
            continue
        if item.category not in _MODEL_SPEND_CATEGORIES or not item.model:
            continue
        by_model[item.model] += item.amount_usd
    if not by_model:
        return None
    return max(by_model.items(), key=lambda kv: kv[1])[0]
