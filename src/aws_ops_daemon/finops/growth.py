"""Decompose Bedrock spend growth into volume, mix, and unit-price effects."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Iterable

from aws_ops_daemon.finops.models import AggregationPeriod, CostBasis, CostLineItem

_MEASURED = {CostBasis.ACTUAL, CostBasis.ALLOCATED}


def cost_growth_decomposition(items: Iterable[CostLineItem]) -> dict[str, float]:
    """Compare the latest half of the daily series to the prior half.

    For each model/category grain:
      delta ≈ volume_effect + price_effect
    where volume_effect = (q1 - q0) * p0 and price_effect = (p1 - p0) * q1
    with p = amount/quantity when quantity > 0.

    Mix effect is residual: total_delta - sum(volume_effect) - sum(price_effect).
    Missing quantities yield NaN-free zeros for that grain's price terms and a note
    metric ``growth_grains_missing_quantity``.
    """
    daily = [
        item
        for item in items
        if item.period == AggregationPeriod.DAILY and item.basis in _MEASURED
    ]
    by_day: dict[date, float] = defaultdict(float)
    for item in daily:
        by_day[item.period_start] += item.amount_usd
    if len(by_day) < 4:
        return {
            "growth_days": float(len(by_day)),
            "growth_total_delta_usd": 0.0,
            "growth_volume_effect_usd": 0.0,
            "growth_price_effect_usd": 0.0,
            "growth_mix_effect_usd": 0.0,
            "growth_grains_missing_quantity": 0.0,
        }

    days = sorted(by_day)
    mid = len(days) // 2
    prior_days = set(days[:mid])
    recent_days = set(days[mid:])

    prior = _grain_totals(daily, prior_days)
    recent = _grain_totals(daily, recent_days)

    volume_effect = 0.0
    price_effect = 0.0
    missing_qty = 0.0
    grains = set(prior) | set(recent)
    for grain in grains:
        a0, q0 = prior.get(grain, (0.0, 0.0))
        a1, q1 = recent.get(grain, (0.0, 0.0))
        if q0 <= 0 or q1 <= 0:
            missing_qty += 1.0
            # Fall back to amount-only residual handled via mix.
            continue
        p0 = a0 / q0
        p1 = a1 / q1
        volume_effect += (q1 - q0) * p0
        price_effect += (p1 - p0) * q1

    prior_total = sum(by_day[d] for d in prior_days)
    recent_total = sum(by_day[d] for d in recent_days)
    total_delta = recent_total - prior_total
    mix_effect = total_delta - volume_effect - price_effect
    return {
        "growth_days": float(len(days)),
        "growth_prior_total_usd": prior_total,
        "growth_recent_total_usd": recent_total,
        "growth_total_delta_usd": total_delta,
        "growth_volume_effect_usd": volume_effect,
        "growth_price_effect_usd": price_effect,
        "growth_mix_effect_usd": mix_effect,
        "growth_grains_missing_quantity": missing_qty,
    }


def _grain_totals(
    items: list[CostLineItem],
    days: set[date],
) -> dict[tuple[str, str], tuple[float, float]]:
    totals: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])
    for item in items:
        if item.period_start not in days:
            continue
        key = (item.model or "unknown", item.category.value)
        totals[key][0] += item.amount_usd
        totals[key][1] += float(item.usage_quantity or 0.0)
    return {key: (vals[0], vals[1]) for key, vals in totals.items()}
