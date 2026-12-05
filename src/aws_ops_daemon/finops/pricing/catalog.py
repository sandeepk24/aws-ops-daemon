"""Versioned model pricing catalog. Rates must come from verified AWS sources."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Iterable

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.finops.models import ModelPriceRate, PriceAvailability
from aws_ops_daemon.schemas.common import MissingDataState


class PricingCatalog(BaseModel):
    """Immutable catalog snapshot of verified (or explicitly missing) rates."""

    model_config = ConfigDict(extra="forbid")

    catalog_version: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: str = "aws_pricing_api"
    rates: list[ModelPriceRate] = Field(default_factory=list)
    state: MissingDataState = MissingDataState.AVAILABLE
    notes: str | None = None

    def find_rate(
        self,
        *,
        region: str,
        model_id: str,
        unit: str,
        inference_tier: str | None = None,
    ) -> ModelPriceRate | None:
        matches = [
            rate
            for rate in self.rates
            if rate.region == region
            and rate.model_id == model_id
            and rate.unit == unit
            and (inference_tier is None or rate.inference_tier == inference_tier)
        ]
        if not matches:
            return None
        verified = [rate for rate in matches if rate.availability == PriceAvailability.VERIFIED]
        return verified[0] if verified else matches[0]

    def missing_rate(
        self,
        *,
        region: str,
        model_id: str,
        unit: str,
        reason: str,
    ) -> ModelPriceRate:
        """Explicit MISSING placeholder — never invent a numeric rate."""
        return ModelPriceRate(
            catalog_version=self.catalog_version,
            service_code="AmazonBedrock",
            region=region,
            model_id=model_id,
            unit=unit,
            rate_usd=None,
            availability=PriceAvailability.MISSING,
            raw_attributes={"reason": reason},
        )


def merge_catalog_rates(catalog_version: str, rates: Iterable[ModelPriceRate]) -> PricingCatalog:
    material = list(rates)
    if not material:
        return PricingCatalog(
            catalog_version=catalog_version,
            rates=[],
            state=MissingDataState.MISSING,
            notes="No verified prices were returned by the AWS Pricing API for requested filters.",
        )
    if any(rate.availability == PriceAvailability.MISSING for rate in material) and any(
        rate.availability == PriceAvailability.VERIFIED for rate in material
    ):
        state = MissingDataState.PARTIAL
    elif all(rate.availability == PriceAvailability.MISSING for rate in material):
        state = MissingDataState.MISSING
    else:
        state = MissingDataState.AVAILABLE
    return PricingCatalog(catalog_version=catalog_version, rates=material, state=state)
