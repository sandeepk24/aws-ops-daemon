"""Dimensional Bedrock spend rollups by account/region/model/app/profile/mode."""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from aws_ops_daemon.finops.models import (
    CostBasis,
    CostCategory,
    CostLineItem,
    TokenKind,
    UsageMode,
)

_MEASURED = {CostBasis.ACTUAL, CostBasis.ALLOCATED}


def dimensional_spend_metrics(items: Iterable[CostLineItem]) -> dict[str, float]:
    """Emit float metrics for dashboards and recommendation bridges.

    String dimensions (top account/model/app/profile) are length-encoded here;
    callers should also record string labels in ``dedup_report`` / snapshot notes.
    """
    measured = [i for i in items if i.basis in _MEASURED]
    metrics: dict[str, float] = {
        "measured_line_items": float(len(measured)),
        "unattributed_usd": sum(i.amount_usd for i in items if i.basis == CostBasis.UNATTRIBUTED),
        "estimated_usd": sum(i.amount_usd for i in items if i.basis == CostBasis.ESTIMATED),
        "measured_usd": sum(i.amount_usd for i in measured),
    }

    for mode in UsageMode:
        metrics[f"usage_mode_{mode.value}_usd"] = sum(
            i.amount_usd for i in measured if i.usage_mode == mode
        )
    for kind in TokenKind:
        metrics[f"token_kind_{kind.value}_usd"] = sum(
            i.amount_usd for i in measured if i.token_kind == kind
        )
    for category in (
        CostCategory.INFERENCE,
        CostCategory.EMBEDDING,
        CostCategory.RERANKING,
        CostCategory.GUARDRAILS,
        CostCategory.PROVISIONED_THROUGHPUT,
    ):
        metrics[f"measured_category_{category.value}_usd"] = sum(
            i.amount_usd for i in measured if i.category == category
        )

    metrics.update(_top_n_dimension(measured, "account_id", "account"))
    metrics.update(_top_n_dimension(measured, "region", "region"))
    metrics.update(_top_n_dimension(measured, "model", "model"))
    metrics.update(_top_n_dimension(measured, "application", "application"))
    metrics.update(_top_n_dimension(measured, "inference_profile", "inference_profile"))

    with_app = sum(i.amount_usd for i in measured if i.application)
    with_model = sum(i.amount_usd for i in measured if i.model)
    with_profile = sum(i.amount_usd for i in measured if i.inference_profile)
    total = metrics["measured_usd"] or 0.0
    metrics["attribution_coverage_application"] = (with_app / total) if total else 0.0
    metrics["attribution_coverage_model"] = (with_model / total) if total else 0.0
    metrics["attribution_coverage_inference_profile"] = (with_profile / total) if total else 0.0
    return metrics


def dimensional_label_report(items: Iterable[CostLineItem]) -> dict[str, object]:
    measured = [i for i in items if i.basis in _MEASURED]
    return {
        "top_account_id": _top_key(measured, "account_id"),
        "top_region": _top_key(measured, "region"),
        "top_model": _top_key(measured, "model"),
        "top_application": _top_key(measured, "application"),
        "top_inference_profile": _top_key(measured, "inference_profile"),
        "distinct_accounts": sorted({i.account_id for i in measured if i.account_id}),
        "distinct_regions": sorted({i.region for i in measured if i.region}),
        "distinct_models": sorted({i.model for i in measured if i.model}),
    }


def cost_per_invocation_metrics(items: Iterable[CostLineItem]) -> dict[str, float]:
    measured = [i for i in items if i.basis in _MEASURED]
    qty = sum(i.usage_quantity or 0.0 for i in measured if i.usage_quantity is not None)
    spend = sum(i.amount_usd for i in measured)
    if qty <= 0:
        return {
            "cost_per_invocation_usd": float("nan"),
            "invocation_usage_quantity": 0.0,
        }
    return {
        "cost_per_invocation_usd": spend / qty,
        "invocation_usage_quantity": qty,
    }


def _top_n_dimension(items: list[CostLineItem], attr: str, prefix: str) -> dict[str, float]:
    buckets: dict[str, float] = defaultdict(float)
    for item in items:
        key = getattr(item, attr, None)
        if not key:
            continue
        buckets[str(key)] += item.amount_usd
    out: dict[str, float] = {f"distinct_{prefix}_count": float(len(buckets))}
    if buckets:
        top_key, top_amount = max(buckets.items(), key=lambda kv: kv[1])
        out[f"top_{prefix}_spend_usd"] = top_amount
        out[f"top_{prefix}_id_len"] = float(len(top_key))
    return out


def _top_key(items: list[CostLineItem], attr: str) -> str | None:
    buckets: dict[str, float] = defaultdict(float)
    for item in items:
        key = getattr(item, attr, None)
        if not key:
            continue
        buckets[str(key)] += item.amount_usd
    if not buckets:
        return None
    return max(buckets.items(), key=lambda kv: kv[1])[0]
