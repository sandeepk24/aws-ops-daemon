"""Cost category attribution and double-counting prevention."""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from aws_ops_daemon.finops.models import (
    CostBasis,
    CostCategory,
    CostEvidenceSource,
    CostLineItem,
)


_INFERENCE_HINTS = ("inference", "invoke", "ondemand", "token", "model")
_EMBED_HINTS = ("embed", "embedding", "titan-embed")
_RERANK_HINTS = ("rerank",)
_GUARDRAIL_HINTS = ("guardrail",)
_PT_HINTS = ("provisioned", "modelunits", "ptu")
_AGENTCORE_HINTS = ("agentcore", "agent-core", "runtime", "gateway", "memory")
_VECTOR_HINTS = ("aoss", "opensearch", "s3vectors", "vector")
_S3_HINTS = ("timedstorage", "s3-", "s3:")
_OBS_HINTS = ("cloudwatch", "xray", "logs", "invocationlogging")


def categorize_usage(*, usage_type: str | None, operation: str | None) -> CostCategory:
    blob = f"{usage_type or ''} {operation or ''}".lower()
    if any(h in blob for h in _GUARDRAIL_HINTS):
        return CostCategory.GUARDRAILS
    if any(h in blob for h in _PT_HINTS):
        return CostCategory.PROVISIONED_THROUGHPUT
    if any(h in blob for h in _EMBED_HINTS):
        return CostCategory.EMBEDDING
    if any(h in blob for h in _RERANK_HINTS):
        return CostCategory.RERANKING
    if any(h in blob for h in _AGENTCORE_HINTS):
        return CostCategory.AGENTCORE
    if any(h in blob for h in _VECTOR_HINTS):
        return CostCategory.VECTOR_STORAGE
    if any(h in blob for h in _S3_HINTS):
        return CostCategory.S3
    if any(h in blob for h in _OBS_HINTS):
        return CostCategory.OBSERVABILITY
    if any(h in blob for h in _INFERENCE_HINTS):
        return CostCategory.INFERENCE
    return CostCategory.UNKNOWN


def prevent_double_counting(items: Iterable[CostLineItem]) -> tuple[list[CostLineItem], dict[str, object]]:
    """Collapse overlapping evidence sources into a single authoritative set.

    Priority for *actual* dollars:
      1) CUR / CUR 2.0
      2) Cost Explorer

    Invocation-log and AgentCore-span rows are retained only as ``estimated``
    evidence for reconciliation and are never summed into actual totals.
    """
    material = list(items)
    actual_sources = {
        CostEvidenceSource.CUR,
        CostEvidenceSource.CUR_V2,
        CostEvidenceSource.COST_EXPLORER,
    }
    estimate_sources = {
        CostEvidenceSource.INVOCATION_ESTIMATE,
        CostEvidenceSource.AGENTCORE_SPAN_ESTIMATE,
    }

    # Prefer CUR over CE at the same grain.
    actual_by_grain: dict[str, CostLineItem] = {}
    dropped_ce = 0
    for item in material:
        if item.evidence_source not in actual_sources:
            continue
        grain = _grain_key(item)
        existing = actual_by_grain.get(grain)
        if existing is None:
            actual_by_grain[grain] = item
            continue
        winner = _prefer_actual(existing, item)
        loser = item if winner is existing else existing
        if loser.evidence_source == CostEvidenceSource.COST_EXPLORER and winner.evidence_source in {
            CostEvidenceSource.CUR,
            CostEvidenceSource.CUR_V2,
        }:
            dropped_ce += 1
        actual_by_grain[grain] = winner

    estimates = [item for item in material if item.evidence_source in estimate_sources]
    # Ensure estimate rows never claim ACTUAL/ALLOCATED basis.
    normalized_estimates: list[CostLineItem] = []
    for item in estimates:
        if item.basis != CostBasis.ESTIMATED:
            item = item.model_copy(update={"basis": CostBasis.ESTIMATED})
        normalized_estimates.append(item)

    selected = list(actual_by_grain.values()) + normalized_estimates
    report = {
        "input_rows": len(material),
        "output_rows": len(selected),
        "actual_rows": len(actual_by_grain),
        "estimate_rows": len(normalized_estimates),
        "dropped_cost_explorer_duplicates": dropped_ce,
        "rule": "CUR>CE for actuals; invocation/agentcore estimates excluded from actual totals",
    }
    return selected, report


def sum_by_basis(items: Iterable[CostLineItem]) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for item in items:
        totals[item.basis.value] += item.amount_usd
    return dict(totals)


def sum_by_category(items: Iterable[CostLineItem], *, basis: CostBasis | None = None) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for item in items:
        if basis is not None and item.basis != basis:
            continue
        totals[item.category.value] += item.amount_usd
    return dict(totals)


def _grain_key(item: CostLineItem) -> str:
    return "|".join(
        [
            item.period.value,
            item.period_start.isoformat(),
            item.account_id or "",
            item.region or "",
            item.model or "",
            item.usage_type or "",
            item.operation or "",
            item.inference_profile or "",
            item.application or "",
            item.category.value,
        ]
    )


def _prefer_actual(left: CostLineItem, right: CostLineItem) -> CostLineItem:
    rank = {
        CostEvidenceSource.CUR_V2: 3,
        CostEvidenceSource.CUR: 2,
        CostEvidenceSource.COST_EXPLORER: 1,
    }
    return left if rank.get(left.evidence_source, 0) >= rank.get(right.evidence_source, 0) else right
