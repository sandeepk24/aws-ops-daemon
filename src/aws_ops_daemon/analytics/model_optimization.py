"""Cross-lens Bedrock model optimization: join FinOps spend with latency grains.

Pure analytics — no new collectors or AWS calls. Missing sides are explicit.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from aws_ops_daemon.finops.models import CostBasis, CostCategory, CostLineItem, FinOpsSnapshot
from aws_ops_daemon.latency.models import PerformanceRates
from aws_ops_daemon.schemas.common import MissingDataState


_MODEL_CATEGORIES = {
    CostCategory.INFERENCE,
    CostCategory.EMBEDDING,
    CostCategory.RERANKING,
}


def join_model_cost_and_latency(
    *,
    finops: FinOpsSnapshot | None,
    rates: list[PerformanceRates] | None,
) -> list[dict[str, Any]]:
    """Return per-model rows with spend, latency, throttling, and error signals."""
    spend: dict[str, dict[str, float]] = defaultdict(
        lambda: {"actual_usd": 0.0, "estimated_usd": 0.0, "invocations": 0.0}
    )
    if finops is not None:
        for item in finops.line_items:
            if item.category not in _MODEL_CATEGORIES or not item.model:
                continue
            bucket = spend[item.model]
            if item.basis in {CostBasis.ACTUAL, CostBasis.ALLOCATED}:
                bucket["actual_usd"] += item.amount_usd
            elif item.basis == CostBasis.ESTIMATED:
                bucket["estimated_usd"] += item.amount_usd
            if item.usage_quantity is not None:
                bucket["invocations"] += float(item.usage_quantity)

    latency: dict[str, PerformanceRates] = {}
    for row in rates or []:
        model = row.model_id or row.grain_key
        if not model:
            continue
        # Prefer the highest p95 row when multiple grains share a model id.
        existing = latency.get(model)
        if existing is None or (row.latency_p95_ms or 0) >= (existing.latency_p95_ms or 0):
            latency[model] = row

    models = sorted(set(spend) | set(latency))
    rows: list[dict[str, Any]] = []
    for model in models:
        money = spend.get(model, {"actual_usd": 0.0, "estimated_usd": 0.0, "invocations": 0.0})
        perf = latency.get(model)
        cost_state = (
            MissingDataState.AVAILABLE
            if money["actual_usd"] or money["estimated_usd"]
            else MissingDataState.MISSING
        )
        latency_state = MissingDataState.AVAILABLE if perf else MissingDataState.MISSING
        expensive_for_simple = False
        if perf is not None and money["actual_usd"] > 0:
            # Heuristic: high spend + low output tokens/sec + low input size suggests
            # a premium model on a simple workload — flagged for review, not auto-action.
            tps = perf.output_tokens_per_second
            inp = perf.input_tokens
            if tps is not None and tps < 20 and inp is not None and inp < 1500:
                expensive_for_simple = True
        rows.append(
            {
                "model": model,
                "actual_usd": money["actual_usd"] or None,
                "estimated_usd": money["estimated_usd"] or None,
                "invocations": money["invocations"] or None,
                "p50_ms": perf.latency_p50_ms if perf else None,
                "p95_ms": perf.latency_p95_ms if perf else None,
                "p99_ms": perf.latency_p99_ms if perf else None,
                "error_rate": perf.error_rate if perf else None,
                "throttle_rate": perf.throttle_rate if perf else None,
                "throughput_tps": perf.output_tokens_per_second if perf else None,
                "cost_state": cost_state.value,
                "latency_state": latency_state.value,
                "expensive_model_simple_workload_candidate": expensive_for_simple,
                "cost_basis": (
                    "actual"
                    if money["actual_usd"]
                    else "estimated"
                    if money["estimated_usd"]
                    else "missing"
                ),
            }
        )
    rows.sort(key=lambda r: (-(r["actual_usd"] or 0.0), -(r["estimated_usd"] or 0.0), r["model"]))
    return rows


def summarize_line_items_by_dimension(
    items: list[CostLineItem],
    *,
    dimension: str,
) -> list[dict[str, Any]]:
    """Aggregate measured spend by a CostLineItem attribute name."""
    buckets: dict[str, dict[str, float]] = defaultdict(
        lambda: {"actual_usd": 0.0, "estimated_usd": 0.0, "unattributed_usd": 0.0}
    )
    for item in items:
        key = getattr(item, dimension, None) or "unattributed"
        bucket = buckets[str(key)]
        if item.basis in {CostBasis.ACTUAL, CostBasis.ALLOCATED}:
            bucket["actual_usd"] += item.amount_usd
        elif item.basis == CostBasis.ESTIMATED:
            bucket["estimated_usd"] += item.amount_usd
        elif item.basis == CostBasis.UNATTRIBUTED:
            bucket["unattributed_usd"] += item.amount_usd
    rows = [{dimension: key, **vals, "cost_basis": _basis_label(vals)} for key, vals in buckets.items()]
    rows.sort(key=lambda r: -float(r["actual_usd"] or 0) - float(r["estimated_usd"] or 0))
    return rows


def _basis_label(vals: dict[str, float]) -> str:
    if vals["actual_usd"]:
        return "actual"
    if vals["estimated_usd"]:
        return "estimated"
    if vals["unattributed_usd"]:
        return "unattributed"
    return "missing"
