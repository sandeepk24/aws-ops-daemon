from datetime import date

from aws_ops_daemon.config.models import FinOpsSettings
from aws_ops_daemon.finops.model_tiers import classify_model_tier, model_spend_metrics
from aws_ops_daemon.finops.models import (
    AggregationPeriod,
    CostBasis,
    CostCategory,
    CostEvidenceSource,
    CostLineItem,
    TokenKind,
    UsageMode,
)
from aws_ops_daemon.finops.usage_classify import (
    classify_token_kind,
    classify_usage_mode,
    enrich_line_classification,
)


def test_usage_mode_and_token_kind_classification() -> None:
    assert classify_usage_mode(usage_type="USE1-Batch-Inference", operation=None) == UsageMode.BATCH
    assert (
        classify_usage_mode(usage_type="USE1-ProvisionedModelUnits", operation=None)
        == UsageMode.PROVISIONED
    )
    assert classify_token_kind(usage_type="CacheReadInputTokens", operation=None) == TokenKind.CACHE_READ
    assert classify_token_kind(usage_type="OutputTokens", operation=None) == TokenKind.OUTPUT
    mode, kind, model = enrich_line_classification(
        usage_type="USE1-Model-anthropic.claude-3-haiku-InputTokens",
        operation="InvokeModel",
        category=CostCategory.INFERENCE,
        model=None,
    )
    assert mode == UsageMode.ON_DEMAND
    assert kind == TokenKind.INPUT
    assert model is not None
    assert "haiku" in model.lower() or "anthropic" in model.lower()


def test_premium_model_spend_share_metrics() -> None:
    settings = FinOpsSettings()
    items = [
        CostLineItem(
            line_id="1",
            period=AggregationPeriod.DAILY,
            period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 2),
            model="anthropic.claude-3-opus-20240229-v1:0",
            category=CostCategory.INFERENCE,
            usage_mode=UsageMode.ON_DEMAND,
            token_kind=TokenKind.INPUT,
            basis=CostBasis.ACTUAL,
            evidence_source=CostEvidenceSource.COST_EXPLORER,
            amount_usd=80.0,
            usage_quantity=100,
        ),
        CostLineItem(
            line_id="2",
            period=AggregationPeriod.DAILY,
            period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 2),
            model="anthropic.claude-3-haiku-20240307-v1:0",
            category=CostCategory.INFERENCE,
            usage_mode=UsageMode.ON_DEMAND,
            token_kind=TokenKind.OUTPUT,
            basis=CostBasis.ACTUAL,
            evidence_source=CostEvidenceSource.COST_EXPLORER,
            amount_usd=20.0,
            usage_quantity=200,
        ),
    ]
    assert classify_model_tier(items[0].model, settings).value == "premium"
    assert classify_model_tier(items[1].model, settings).value == "standard"
    metrics = model_spend_metrics(items, settings)
    assert metrics["premium_model_spend_share"] == 0.8
    assert metrics["estimated_model_spend_usd"] == 100.0
    assert metrics["model_invocation_count"] == 300.0
