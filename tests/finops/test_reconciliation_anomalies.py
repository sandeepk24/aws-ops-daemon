from datetime import date, timedelta

from aws_ops_daemon.config.models import FinOpsSettings
from aws_ops_daemon.finops.anomalies import detect_cost_anomalies
from aws_ops_daemon.finops.models import (
    AggregationPeriod,
    CostBasis,
    CostCategory,
    CostEvidenceSource,
    CostLineItem,
    InvocationCostEstimate,
    PriceAvailability,
)
from aws_ops_daemon.finops.reconciliation import reconcile_estimates_to_actuals
from aws_ops_daemon.schemas.common import MissingDataState


def test_reconciliation_marks_missing_estimates() -> None:
    actual = CostLineItem(
        line_id="a1",
        period=AggregationPeriod.DAILY,
        period_start=date.today(),
        period_end=date.today(),
        model="model-a",
        region="us-east-1",
        category=CostCategory.INFERENCE,
        basis=CostBasis.ACTUAL,
        evidence_source=CostEvidenceSource.COST_EXPLORER,
        amount_usd=5.0,
    )
    estimate = InvocationCostEstimate(
        estimate_id="e1",
        model_id="model-a",
        region="us-east-1",
        input_tokens=10,
        output_tokens=10,
        estimated_usd=None,
        price_availability=PriceAvailability.MISSING,
        missing_rate_fields=["input_token_rate"],
    )
    rows = reconcile_estimates_to_actuals([actual], [estimate])
    assert rows[0].status == MissingDataState.MISSING
    assert rows[0].actual_usd == 5.0
    assert rows[0].estimated_usd is None


def test_growth_and_idle_anomalies() -> None:
    settings = FinOpsSettings(anomaly_growth_pct_threshold=10.0, idle_provisioned_utilization_threshold=0.2)
    start = date.today() - timedelta(days=13)
    items = []
    for offset in range(14):
        day = start + timedelta(days=offset)
        amount = 1.0 if offset < 7 else 5.0
        items.append(
            CostLineItem(
                line_id=f"d{offset}",
                period=AggregationPeriod.DAILY,
                period_start=day,
                period_end=day,
                category=CostCategory.INFERENCE,
                basis=CostBasis.ACTUAL,
                evidence_source=CostEvidenceSource.COST_EXPLORER,
                amount_usd=amount,
                model="model-a",
            )
        )
    anomalies = detect_cost_anomalies(
        items,
        settings,
        provisioned_utilization={"arn:aws:bedrock:us-east-1:111122223333:provisioned-model/x": 0.05},
    )
    types = {item.anomaly_type for item in anomalies}
    assert "cost_growth_daily" in types
    assert "idle_provisioned_capacity" in types
