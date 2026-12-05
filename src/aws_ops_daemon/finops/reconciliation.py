"""Reconcile estimated invocation costs against actual CUR/CE aggregates."""

from __future__ import annotations

from collections import defaultdict

from aws_ops_daemon.finops.models import (
    CostBasis,
    CostEvidenceSource,
    CostLineItem,
    InvocationCostEstimate,
    ReconciliationRow,
)
from aws_ops_daemon.schemas.common import MissingDataState


def reconcile_estimates_to_actuals(
    line_items: list[CostLineItem],
    estimates: list[InvocationCostEstimate],
) -> list[ReconciliationRow]:
    """Compare estimated vs actual at model/region/day-compatible grains.

    Compatible level: model + region. Actuals come only from CUR/CE rows.
    Estimates never contribute to the actual side.
    """
    actuals: dict[str, float] = defaultdict(float)
    for item in line_items:
        if item.evidence_source in {
            CostEvidenceSource.COST_EXPLORER,
            CostEvidenceSource.CUR,
            CostEvidenceSource.CUR_V2,
        } and item.basis in {CostBasis.ACTUAL, CostBasis.ALLOCATED}:
            key = _grain(item.model, item.region)
            actuals[key] += item.amount_usd

    estimated: dict[str, float] = defaultdict(float)
    missing_estimate_grains: set[str] = set()
    for estimate in estimates:
        key = _grain(estimate.model_id, estimate.region)
        if estimate.estimated_usd is None:
            missing_estimate_grains.add(key)
            continue
        estimated[key] += estimate.estimated_usd

    keys = sorted(set(actuals) | set(estimated) | missing_estimate_grains)
    rows: list[ReconciliationRow] = []
    for key in keys:
        actual = actuals.get(key)
        est = estimated.get(key)
        if key in missing_estimate_grains and est is None:
            rows.append(
                ReconciliationRow(
                    grain_key=key,
                    actual_usd=actual,
                    estimated_usd=None,
                    delta_usd=None,
                    delta_pct=None,
                    status=MissingDataState.MISSING,
                    notes="Estimated side withheld because verified pricing rates were missing.",
                )
            )
            continue
        if actual is None or est is None:
            rows.append(
                ReconciliationRow(
                    grain_key=key,
                    actual_usd=actual,
                    estimated_usd=est,
                    delta_usd=None,
                    delta_pct=None,
                    status=MissingDataState.PARTIAL,
                    notes="Only one side of the reconciliation grain is available.",
                )
            )
            continue
        delta = est - actual
        delta_pct = (delta / actual * 100.0) if actual else None
        rows.append(
            ReconciliationRow(
                grain_key=key,
                actual_usd=actual,
                estimated_usd=est,
                delta_usd=delta,
                delta_pct=delta_pct,
                status=MissingDataState.AVAILABLE,
            )
        )
    return rows


def _grain(model: str | None, region: str | None) -> str:
    return f"model={model or 'unknown'}|region={region or 'unknown'}"
