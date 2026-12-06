"""Attach FinOps Pricing-API estimates to prompt invocation records.

Never invents rates. Records without a model/region or with MISSING pricing stay
``estimated_usd_status=MISSING``.
"""

from __future__ import annotations

import logging

from aws_ops_daemon.finops.models import PriceAvailability
from aws_ops_daemon.finops.pricing.catalog import PricingCatalog
from aws_ops_daemon.finops.pricing.semantics import estimate_invocation_cost
from aws_ops_daemon.prompts.models import NormalizedInvocationRecord
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.prompts.costing")


def attach_invocation_cost_estimates(
    records: list[NormalizedInvocationRecord],
    catalog: PricingCatalog | None,
    *,
    default_region: str,
) -> list[NormalizedInvocationRecord]:
    """Return records with estimated USD fields filled when Pricing rates verify."""
    if catalog is None:
        return records
    updated: list[NormalizedInvocationRecord] = []
    for record in records:
        if record.estimated_usd is not None and record.estimated_usd_status == MissingDataState.AVAILABLE:
            updated.append(record)
            continue
        model_id = record.model_id
        region = record.region or default_region
        if not model_id or record.input_tokens is None or record.output_tokens is None:
            updated.append(record)
            continue
        try:
            estimate = estimate_invocation_cost(
                catalog,
                model_id=model_id,
                region=region,
                input_tokens=int(record.input_tokens),
                output_tokens=int(record.output_tokens),
                cache_read_tokens=int(record.cache_read_tokens or 0),
                cache_write_tokens=int(record.cache_write_tokens or 0),
            )
        except Exception as exc:  # pragma: no cover - defensive
            LOGGER.warning("invocation cost estimate failed: %s", type(exc).__name__)
            updated.append(record)
            continue
        if estimate.price_availability != PriceAvailability.VERIFIED or estimate.estimated_usd is None:
            updated.append(
                record.model_copy(
                    update={
                        "estimated_usd": None,
                        "estimated_usd_status": MissingDataState.MISSING,
                        "parse_warnings": list(record.parse_warnings)
                        + [f"pricing_missing:{','.join(estimate.missing_rate_fields)}"],
                    }
                )
            )
            continue
        updated.append(
            record.model_copy(
                update={
                    "estimated_usd": estimate.estimated_usd,
                    "estimated_usd_status": MissingDataState.AVAILABLE,
                    "estimated_input_cost_usd": estimate.input_cost_usd,
                    "estimated_output_cost_usd": estimate.output_cost_usd,
                    "estimated_cache_read_cost_usd": estimate.cache_read_cost_usd,
                    "estimated_cache_write_cost_usd": estimate.cache_write_cost_usd,
                }
            )
        )
    return updated
