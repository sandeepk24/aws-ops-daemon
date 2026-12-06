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
    Component costs (input/output/cache) are returned when rates verify.
    """
    missing: list[str] = []
    input_cost = 0.0
    output_cost = 0.0
    cache_read_cost = 0.0
    cache_write_cost = 0.0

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
        input_cost = (input_tokens / 1000.0) * input_rate.rate_usd

    if output_rate is None or output_rate.availability != PriceAvailability.VERIFIED or output_rate.rate_usd is None:
        missing.append("output_token_rate")
    else:
        output_cost = (output_tokens / 1000.0) * output_rate.rate_usd

    if cache_read_tokens:
        cache_read = input_rate.cache_read_rate_usd if input_rate else None
        if cache_read is None:
            missing.append("cache_read_rate")
        else:
            cache_read_cost = (cache_read_tokens / 1000.0) * cache_read

    if cache_write_tokens:
        cache_write = input_rate.cache_write_rate_usd if input_rate else None
        if cache_write is None:
            missing.append("cache_write_rate")
        else:
            cache_write_cost = (cache_write_tokens / 1000.0) * cache_write

    # Context threshold surcharge only when both threshold and rate are verified.
    if (
        input_rate
        and input_rate.context_threshold_tokens is not None
        and input_rate.context_rate_usd is not None
        and input_tokens > input_rate.context_threshold_tokens
    ):
        overflow = input_tokens - input_rate.context_threshold_tokens
        input_cost += (overflow / 1000.0) * input_rate.context_rate_usd

    total = input_cost + output_cost + cache_read_cost + cache_write_cost
    catalog_version = catalog.catalog_version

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
            input_cost_usd=None,
            output_cost_usd=None,
            cache_read_cost_usd=None,
            cache_write_cost_usd=None,
            inference_tier=inference_tier or (input_rate.inference_tier if input_rate else None),
            pricing_catalog_version=catalog_version,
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
        input_cost_usd=input_cost,
        output_cost_usd=output_cost,
        cache_read_cost_usd=cache_read_cost if cache_read_tokens else 0.0,
        cache_write_cost_usd=cache_write_cost if cache_write_tokens else 0.0,
        inference_tier=inference_tier or (input_rate.inference_tier if input_rate else None),
        pricing_catalog_version=catalog_version,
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
