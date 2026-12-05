from datetime import date

from aws_ops_daemon.finops.attribution import categorize_usage, prevent_double_counting, sum_by_basis
from aws_ops_daemon.finops.models import (
    AggregationPeriod,
    CostBasis,
    CostCategory,
    CostEvidenceSource,
    CostLineItem,
)


def _item(source: CostEvidenceSource, amount: float, basis: CostBasis = CostBasis.ACTUAL) -> CostLineItem:
    return CostLineItem(
        line_id=f"{source}:{amount}",
        period=AggregationPeriod.DAILY,
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2),
        account_id="111122223333",
        region="us-east-1",
        model="anthropic.claude",
        usage_type="USE1-ModelInference",
        operation="InvokeModel",
        category=CostCategory.INFERENCE,
        basis=basis,
        evidence_source=source,
        amount_usd=amount,
    )


def test_categorize_usage_families() -> None:
    assert categorize_usage(usage_type="EmbedTokens", operation=None) == CostCategory.EMBEDDING
    assert categorize_usage(usage_type="ProvisionedModelUnits", operation=None) == CostCategory.PROVISIONED_THROUGHPUT
    assert categorize_usage(usage_type="Guardrail", operation=None) == CostCategory.GUARDRAILS
    assert categorize_usage(usage_type="AgentCore-Runtime", operation=None) == CostCategory.AGENTCORE


def test_prevent_double_counting_prefers_cur_over_ce() -> None:
    items = [
        _item(CostEvidenceSource.COST_EXPLORER, 10.0),
        _item(CostEvidenceSource.CUR_V2, 12.0),
        _item(CostEvidenceSource.INVOCATION_ESTIMATE, 11.0, basis=CostBasis.ESTIMATED),
    ]
    selected, report = prevent_double_counting(items)
    assert report["dropped_cost_explorer_duplicates"] == 1
    actual = [row for row in selected if row.basis != CostBasis.ESTIMATED]
    estimates = [row for row in selected if row.basis == CostBasis.ESTIMATED]
    assert len(actual) == 1
    assert actual[0].evidence_source == CostEvidenceSource.CUR_V2
    assert actual[0].amount_usd == 12.0
    assert len(estimates) == 1
    totals = sum_by_basis(selected)
    assert totals[CostBasis.ACTUAL.value] == 12.0
    assert totals[CostBasis.ESTIMATED.value] == 11.0
