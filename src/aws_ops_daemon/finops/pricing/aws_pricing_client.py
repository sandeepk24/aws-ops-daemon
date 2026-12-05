"""Fetch Bedrock prices from the AWS Price List API. Never invent rates."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import FinOpsSettings
from aws_ops_daemon.finops.api_catalog import assert_finops_operation_allowed
from aws_ops_daemon.finops.models import ModelPriceRate, PriceAvailability
from aws_ops_daemon.finops.pricing.catalog import PricingCatalog, merge_catalog_rates

LOGGER = logging.getLogger("aws_ops_daemon.finops.pricing")


class AwsPricingCatalogClient:
    """Build a versioned pricing catalog exclusively from AWS Pricing GetProducts."""

    def __init__(
        self,
        settings: FinOpsSettings,
        session_factory: AwsSessionFactory,
        management_target: SessionTarget,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._management_target = management_target

    def fetch_catalog(self) -> PricingCatalog:
        if not self._settings.pricing_api_enabled:
            return PricingCatalog(
                catalog_version=f"disabled-{uuid.uuid4().hex[:8]}",
                rates=[],
                state=__import__(
                    "aws_ops_daemon.schemas.common", fromlist=["MissingDataState"]
                ).MissingDataState.MISSING,
                notes="pricing_api_enabled is false",
            )

        assert_finops_operation_allowed("pricing", "GetProducts")
        # Pricing API is regional endpoint typically served from us-east-1.
        session = self._session_factory.create_target_session(
            SessionTarget(account=self._management_target.account, region=self._settings.pricing_region)
        )
        client = session.client("pricing", region_name=self._settings.pricing_region)
        catalog_version = f"aws-pricing-{uuid.uuid4().hex[:12]}"
        rates: list[ModelPriceRate] = []

        for service_code in self._settings.pricing_service_codes:
            rates.extend(self._fetch_service_products(client, service_code, catalog_version))

        catalog = merge_catalog_rates(catalog_version, rates)
        LOGGER.info(
            "built pricing catalog",
            extra={
                "catalog_version": catalog.catalog_version,
                "rates": len(catalog.rates),
                "state": catalog.state.value,
            },
        )
        return catalog

    def _fetch_service_products(
        self,
        client: Any,
        service_code: str,
        catalog_version: str,
    ) -> list[ModelPriceRate]:
        rates: list[ModelPriceRate] = []
        next_token: str | None = None
        while True:
            kwargs: dict[str, Any] = {
                "ServiceCode": service_code,
                "MaxResults": 100,
            }
            if next_token:
                kwargs["NextToken"] = next_token
            try:
                response = client.get_products(**kwargs)
            except Exception as exc:
                LOGGER.warning(
                    "pricing GetProducts failed; recording explicit MISSING catalog rows",
                    extra={"service_code": service_code, "error": str(exc)},
                )
                rates.append(
                    ModelPriceRate(
                        catalog_version=catalog_version,
                        service_code=service_code,
                        region="*",
                        model_id="*",
                        unit="*",
                        rate_usd=None,
                        availability=PriceAvailability.MISSING,
                        raw_attributes={"error": type(exc).__name__, "message": str(exc)},
                    )
                )
                return rates

            for raw in response.get("PriceList") or []:
                parsed = json.loads(raw) if isinstance(raw, str) else raw
                rates.extend(self._parse_price_list_item(parsed, catalog_version, service_code))

            next_token = response.get("NextToken")
            if not next_token:
                break
        return rates

    def _parse_price_list_item(
        self,
        item: dict[str, Any],
        catalog_version: str,
        service_code: str,
    ) -> list[ModelPriceRate]:
        product = item.get("product") or {}
        attributes = product.get("attributes") or {}
        sku = product.get("sku")
        model_id = (
            attributes.get("model")
            or attributes.get("modelId")
            or attributes.get("titanModel")
            or attributes.get("productFamily")
            or attributes.get("usagetype")
        )
        region = attributes.get("regionCode") or attributes.get("location") or "unknown"
        inference_tier = attributes.get("inferenceType") or attributes.get("tier")
        model_version = attributes.get("modelVersion") or attributes.get("version")
        terms = item.get("terms") or {}
        on_demand = terms.get("OnDemand") or {}
        rates: list[ModelPriceRate] = []
        for term in on_demand.values():
            price_dimensions = term.get("priceDimensions") or {}
            effective = term.get("effectiveDate")
            effective_start = _parse_date(effective)
            for dimension in price_dimensions.values():
                unit = dimension.get("unit") or attributes.get("unit") or "Unknown"
                price_per_unit = (dimension.get("pricePerUnit") or {}).get("USD")
                if price_per_unit is None:
                    # Explicitly mark missing rather than inventing 0.
                    rates.append(
                        ModelPriceRate(
                            catalog_version=catalog_version,
                            service_code=service_code,
                            region=str(region),
                            model_id=str(model_id or "unknown"),
                            model_version=model_version,
                            inference_tier=inference_tier,
                            unit=str(unit),
                            rate_usd=None,
                            availability=PriceAvailability.MISSING,
                            sku=sku,
                            effective_start=effective_start,
                            raw_attributes=attributes,
                        )
                    )
                    continue
                try:
                    rate_usd = float(price_per_unit)
                except (TypeError, ValueError):
                    rates.append(
                        ModelPriceRate(
                            catalog_version=catalog_version,
                            service_code=service_code,
                            region=str(region),
                            model_id=str(model_id or "unknown"),
                            model_version=model_version,
                            inference_tier=inference_tier,
                            unit=str(unit),
                            rate_usd=None,
                            availability=PriceAvailability.MISSING,
                            sku=sku,
                            effective_start=effective_start,
                            raw_attributes={"unparseable_price": price_per_unit, **attributes},
                        )
                    )
                    continue
                rates.append(
                    ModelPriceRate(
                        catalog_version=catalog_version,
                        service_code=service_code,
                        region=str(region),
                        model_id=str(model_id or "unknown"),
                        model_version=model_version,
                        inference_tier=inference_tier,
                        unit=str(unit),
                        rate_usd=rate_usd,
                        availability=PriceAvailability.VERIFIED,
                        sku=sku,
                        effective_start=effective_start,
                        # Cache / context fields are populated only when present in attributes.
                        cache_read_rate_usd=_optional_float(attributes.get("cacheReadPrice")),
                        cache_write_rate_usd=_optional_float(attributes.get("cacheWritePrice")),
                        context_threshold_tokens=_optional_int(attributes.get("contextThresholdTokens")),
                        context_rate_usd=_optional_float(attributes.get("contextPrice")),
                        raw_attributes=attributes,
                    )
                )
        return rates


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
