from datetime import UTC, datetime

from aws_ops_daemon.finops.models import ModelPriceRate, PriceAvailability
from aws_ops_daemon.finops.pricing.catalog import PricingCatalog
from aws_ops_daemon.finops.pricing.semantics import estimate_invocation_cost


def test_estimate_withholds_when_rates_missing() -> None:
    catalog = PricingCatalog(catalog_version="v1", rates=[])
    estimate = estimate_invocation_cost(
        catalog,
        model_id="anthropic.claude-3-haiku-20240307-v1:0",
        region="us-east-1",
        input_tokens=1000,
        output_tokens=500,
    )
    assert estimate.estimated_usd is None
    assert estimate.price_availability == PriceAvailability.MISSING
    assert "input_token_rate" in estimate.missing_rate_fields


def test_estimate_uses_verified_rates_only() -> None:
    catalog = PricingCatalog(
        catalog_version="v1",
        rates=[
            ModelPriceRate(
                catalog_version="v1",
                service_code="AmazonBedrock",
                region="us-east-1",
                model_id="anthropic.claude-3-haiku-20240307-v1:0",
                unit="1K input tokens",
                rate_usd=0.00025,
                availability=PriceAvailability.VERIFIED,
                observed_at=datetime.now(UTC),
            ),
            ModelPriceRate(
                catalog_version="v1",
                service_code="AmazonBedrock",
                region="us-east-1",
                model_id="anthropic.claude-3-haiku-20240307-v1:0",
                unit="1K output tokens",
                rate_usd=0.00125,
                availability=PriceAvailability.VERIFIED,
                observed_at=datetime.now(UTC),
            ),
        ],
    )
    estimate = estimate_invocation_cost(
        catalog,
        model_id="anthropic.claude-3-haiku-20240307-v1:0",
        region="us-east-1",
        input_tokens=1000,
        output_tokens=1000,
    )
    assert estimate.estimated_usd == 0.0015
    assert estimate.price_availability == PriceAvailability.VERIFIED
