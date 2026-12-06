from datetime import date, timedelta
from pathlib import Path

from aws_ops_daemon.finops.growth import cost_growth_decomposition
from aws_ops_daemon.finops.models import (
    AggregationPeriod,
    CostBasis,
    CostCategory,
    CostEvidenceSource,
    CostLineItem,
    FinOpsSnapshot,
    UsageMode,
)
from aws_ops_daemon.finops.repository import FinOpsRepository
from aws_ops_daemon.schemas.common import MissingDataState


def test_growth_decomposition_separates_volume_and_price() -> None:
    start = date(2026, 1, 1)
    items: list[CostLineItem] = []
    for offset in range(8):
        day = start + timedelta(days=offset)
        # Prior half: qty=10 @ $1; recent half: qty=20 @ $2 → volume + price effects.
        qty = 10.0 if offset < 4 else 20.0
        price = 1.0 if offset < 4 else 2.0
        items.append(
            CostLineItem(
                line_id=f"g{offset}",
                period=AggregationPeriod.DAILY,
                period_start=day,
                period_end=day,
                model="model-a",
                category=CostCategory.INFERENCE,
                usage_mode=UsageMode.ON_DEMAND,
                basis=CostBasis.ACTUAL,
                evidence_source=CostEvidenceSource.COST_EXPLORER,
                amount_usd=qty * price,
                usage_quantity=qty,
            )
        )
    metrics = cost_growth_decomposition(items)
    assert metrics["growth_total_delta_usd"] > 0
    assert metrics["growth_volume_effect_usd"] != 0 or metrics["growth_price_effect_usd"] != 0


def test_finops_repository_batch_inserts_cost_rows(tmp_path: Path) -> None:
    repo = FinOpsRepository(tmp_path / "finops.sqlite3")
    repo.initialize()
    items = [
        CostLineItem(
            line_id=f"r{i}",
            period=AggregationPeriod.DAILY,
            period_start=date(2026, 2, 1),
            period_end=date(2026, 2, 2),
            account_id="111122223333",
            region="us-east-1",
            model="model-a",
            application="billing",
            category=CostCategory.INFERENCE,
            usage_mode=UsageMode.ON_DEMAND,
            basis=CostBasis.ACTUAL,
            evidence_source=CostEvidenceSource.CUR_V2,
            amount_usd=float(i + 1),
            usage_quantity=1.0,
        )
        for i in range(5)
    ]
    snapshot = FinOpsSnapshot(
        snapshot_id="snap-rows",
        state=MissingDataState.AVAILABLE,
        line_items=items,
        metrics={"actual_total_usd": 15.0},
        summary="test",
    )
    repo.save_snapshot(snapshot)
    rows = repo.query_cost_rows("snap-rows", model="model-a")
    assert len(rows) == 5
    assert rows[0]["amount_usd"] == 5.0
