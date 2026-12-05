"""Monthly forecasts and historical cost trend metrics."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from aws_ops_daemon.finops.models import (
    AggregationPeriod,
    CostBasis,
    CostForecastPoint,
    CostLineItem,
)
from aws_ops_daemon.schemas.common import MissingDataState


def build_forecasts_from_ce(response: dict[str, Any] | None) -> list[CostForecastPoint]:
    if not response:
        return [
            CostForecastPoint(
                period_start=date.today(),
                period_end=date.today(),
                forecast_usd=None,
                source="cost_explorer",
                status=MissingDataState.MISSING,
                reason="Cost Explorer forecast response unavailable",
            )
        ]
    points: list[CostForecastPoint] = []
    for row in response.get("ForecastResultsByTime") or []:
        start = date.fromisoformat(row["TimePeriod"]["Start"])
        end = date.fromisoformat(row["TimePeriod"]["End"])
        mean = row.get("MeanValue")
        points.append(
            CostForecastPoint(
                period_start=start,
                period_end=end,
                forecast_usd=float(mean) if mean is not None else None,
                lower_bound_usd=_maybe_float((row.get("PredictionIntervalLowerBound"))),
                upper_bound_usd=_maybe_float((row.get("PredictionIntervalUpperBound"))),
                source="cost_explorer",
                status=MissingDataState.AVAILABLE if mean is not None else MissingDataState.MISSING,
                reason=None if mean is not None else "MeanValue missing from CE forecast",
            )
        )
    if not points:
        total = response.get("Total") or {}
        amount = total.get("Amount")
        points.append(
            CostForecastPoint(
                period_start=date.today(),
                period_end=date.today() + timedelta(days=30),
                forecast_usd=float(amount) if amount is not None else None,
                source="cost_explorer",
                status=MissingDataState.AVAILABLE if amount is not None else MissingDataState.MISSING,
            )
        )
    return points


def historical_trend_metrics(items: list[CostLineItem]) -> dict[str, float]:
    """Compute historical cost trend metrics from actual/allocated daily spend."""
    daily = [
        item
        for item in items
        if item.period == AggregationPeriod.DAILY and item.basis in {CostBasis.ACTUAL, CostBasis.ALLOCATED}
    ]
    by_day: dict[date, float] = defaultdict(float)
    for item in daily:
        by_day[item.period_start] += item.amount_usd
    if not by_day:
        return {
            "historical_days": 0.0,
            "historical_total_usd": 0.0,
            "historical_avg_daily_usd": 0.0,
            "historical_slope_usd_per_day": 0.0,
        }
    days = sorted(by_day)
    values = [by_day[day] for day in days]
    total = sum(values)
    avg = total / len(values)
    # Simple least-squares slope against day index.
    n = len(values)
    x_mean = (n - 1) / 2.0
    y_mean = avg
    numer = sum((index - x_mean) * (value - y_mean) for index, value in enumerate(values))
    denom = sum((index - x_mean) ** 2 for index in range(n)) or 1.0
    slope = numer / denom
    return {
        "historical_days": float(n),
        "historical_total_usd": total,
        "historical_avg_daily_usd": avg,
        "historical_slope_usd_per_day": slope,
    }


def cost_per_successful_request(
    *,
    actual_usd: float,
    successful_requests: float | None,
) -> dict[str, float]:
    if successful_requests is None:
        return {
            "cost_per_successful_request_usd": float("nan"),
            "successful_requests": float("nan"),
        }
    if successful_requests <= 0:
        return {
            "cost_per_successful_request_usd": float("nan"),
            "successful_requests": 0.0,
        }
    return {
        "cost_per_successful_request_usd": actual_usd / successful_requests,
        "successful_requests": successful_requests,
    }


def _maybe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
