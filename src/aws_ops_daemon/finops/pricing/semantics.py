"""Model-specific billing semantics for estimated per-invocation costs."""

from __future__ import annotations

import uuid

from aws_ops_daemon.finops.models import (
    CostBasis,
    CostEvidenceSource,
    InvocationCostEstimate,
    PriceAvailability,
)
from aws_ops_daemon.finops.pricing.catalog import PricingCatalog


def estimate_invocation_cost(
    catalog: PricingCatalog,
    *,
    model_id: str,
    region: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    inference_tier: str | None = None,
) -> InvocationCostEstimate:
    """Estimate invocation USD using verified rates only.

    If any required rate is missing from the AWS Pricing catalog, the estimate is
    marked MISSING and ``estimated_usd`` remains None. Rates are never invented.
    """
    missing: list[str] = []
    total = 0.0

    input_rate = catalog.find_rate(
        region=region,
        model_id=model_id,
        unit=_prefer_unit(catalog, region, model_id, ("1K input tokens", "inputTokens", "Tokens")),
        inference_tier=inference_tier,
    )
    output_rate = catalog.find_rate(
        region=region,
        model_id=model_id,
        unit=_prefer_unit(catalog, region, model_id, ("1K output tokens", "outputTokens", "Tokens")),
        inference_tier=inference_tier,
    )

    if input_rate is None or input_rate.availability != PriceAvailability.VERIFIED or input_rate.rate_usd is None:
        missing.append("input_token_rate")
    else:
        total += (input_tokens / 1000.0) * input_rate.rate_usd

    if output_rate is None or output_rate.availability != PriceAvailability.VERIFIED or output_rate.rate_usd is None:
        missing.append("output_token_rate")
    else:
        total += (output_tokens / 1000.0) * output_rate.rate_usd

    if cache_read_tokens:
        cache_read = input_rate.cache_read_rate_usd if input_rate else None
        if cache_read is None:
            missing.append("cache_read_rate")
        else:
            total += (cache_read_tokens / 1000.0) * cache_read

    if cache_write_tokens:
        cache_write = input_rate.cache_write_rate_usd if input_rate else None
        if cache_write is None:
            missing.append("cache_write_rate")
        else:
            total += (cache_write_tokens / 1000.0) * cache_write

    # Context threshold surcharge only when both threshold and rate are verified.
    if (
        input_rate
        and input_rate.context_threshold_tokens is not None
        and input_rate.context_rate_usd is not None
        and input_tokens > input_rate.context_threshold_tokens
    ):
        overflow = input_tokens - input_rate.context_threshold_tokens
        total += (overflow / 1000.0) * input_rate.context_rate_usd

    if missing:
        return InvocationCostEstimate(
            estimate_id=str(uuid.uuid4()),
            model_id=model_id,
            region=region,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_write_tokens=cache_write_tokens,
            estimated_usd=None,
            basis=CostBasis.ESTIMATED,
            price_availability=PriceAvailability.MISSING,
            missing_rate_fields=missing,
            evidence_source=CostEvidenceSource.INVOCATION_ESTIMATE,
            notes="Missing verified AWS Pricing rates; estimate withheld.",
        )

    return InvocationCostEstimate(
        estimate_id=str(uuid.uuid4()),
        model_id=model_id,
        region=region,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
        estimated_usd=total,
        basis=CostBasis.ESTIMATED,
        price_availability=PriceAvailability.VERIFIED,
        missing_rate_fields=[],
        evidence_source=CostEvidenceSource.INVOCATION_ESTIMATE,
    )


def _prefer_unit(
    catalog: PricingCatalog,
    region: str,
    model_id: str,
    candidates: tuple[str, ...],
) -> str:
    for unit in candidates:
        rate = catalog.find_rate(region=region, model_id=model_id, unit=unit)
        if rate and rate.availability == PriceAvailability.VERIFIED:
            return unit
    return candidates[0]
