from datetime import date

from aws_ops_daemon.analytics.model_optimization import join_model_cost_and_latency
from aws_ops_daemon.finops.models import (
    AggregationPeriod,
    CostBasis,
    CostCategory,
    CostEvidenceSource,
    CostLineItem,
    FinOpsSnapshot,
)
from aws_ops_daemon.latency.models import PerformanceRates
from aws_ops_daemon.schemas.common import MissingDataState


def test_join_model_cost_and_latency_marks_missing_sides() -> None:
    finops = FinOpsSnapshot(
        snapshot_id="s1",
        state=MissingDataState.AVAILABLE,
        line_items=[
            CostLineItem(
                line_id="1",
                period=AggregationPeriod.DAILY,
                period_start=date(2026, 1, 1),
                period_end=date(2026, 1, 2),
                model="premium-model",
                category=CostCategory.INFERENCE,
                basis=CostBasis.ACTUAL,
                evidence_source=CostEvidenceSource.COST_EXPLORER,
                amount_usd=50.0,
                usage_quantity=10,
            )
        ],
    )
    rates = [
        PerformanceRates(
            grain_key="premium-model",
            model_id="premium-model",
            latency_p95_ms=1200.0,
            error_rate=0.01,
            throttle_rate=0.02,
            input_tokens=500,
            output_tokens_per_second=5.0,
        ),
        PerformanceRates(
            grain_key="latency-only",
            model_id="latency-only",
            latency_p95_ms=100.0,
        ),
    ]
    rows = join_model_cost_and_latency(finops=finops, rates=rates)
    by_model = {r["model"]: r for r in rows}
    assert by_model["premium-model"]["actual_usd"] == 50.0
    assert by_model["premium-model"]["p95_ms"] == 1200.0
    assert by_model["premium-model"]["expensive_model_simple_workload_candidate"] is True
    assert by_model["latency-only"]["cost_state"] == MissingDataState.MISSING.value
    assert by_model["latency-only"]["latency_state"] == MissingDataState.AVAILABLE.value
