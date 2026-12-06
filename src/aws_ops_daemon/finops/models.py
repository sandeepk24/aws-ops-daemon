"""Typed Bedrock FinOps cost models."""

from __future__ import annotations

from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.schemas.common import MissingDataState


class CostEvidenceSource(StrEnum):
    """Provenance of a cost observation. Used to prevent double counting."""

    COST_EXPLORER = "cost_explorer"
    CUR = "cur"
    CUR_V2 = "cur_v2"
    INVOCATION_ESTIMATE = "invocation_estimate"
    AGENTCORE_SPAN_ESTIMATE = "agentcore_span_estimate"
    PRICING_CATALOG = "pricing_catalog"


class CostBasis(StrEnum):
    """How a dollar amount should be interpreted."""

    ACTUAL = "actual"  # billed amount from CE/CUR
    ESTIMATED = "estimated"  # computed from usage * verified rates
    ALLOCATED = "allocated"  # actual dollars attributed via tags/dimensions
    UNATTRIBUTED = "unattributed"  # actual dollars that could not be attributed


class CostCategory(StrEnum):
    """High-level Bedrock / AI cost categories."""

    INFERENCE = "inference"
    EMBEDDING = "embedding"
    RERANKING = "reranking"
    GUARDRAILS = "guardrails"
    PROVISIONED_THROUGHPUT = "provisioned_throughput"
    AGENTCORE = "agentcore"
    VECTOR_STORAGE = "vector_storage"
    S3 = "s3"
    OBSERVABILITY = "observability"
    OTHER = "other"
    UNKNOWN = "unknown"


class UsageMode(StrEnum):
    """Bedrock capacity / invocation mode inferred from usage types."""

    ON_DEMAND = "on_demand"
    BATCH = "batch"
    PROVISIONED = "provisioned"
    UNKNOWN = "unknown"


class TokenKind(StrEnum):
    """Token billing facet when identifiable from usage type / operation."""

    INPUT = "input"
    OUTPUT = "output"
    CACHE_READ = "cache_read"
    CACHE_WRITE = "cache_write"
    OTHER = "other"
    UNKNOWN = "unknown"


class AggregationPeriod(StrEnum):
    DAILY = "DAILY"
    WEEKLY = "WEEKLY"
    MONTHLY = "MONTHLY"


class CostLineItem(BaseModel):
    """Normalized cost observation at one aggregation grain."""

    model_config = ConfigDict(extra="forbid")

    line_id: str
    period: AggregationPeriod
    period_start: date
    period_end: date
    account_id: str | None = None
    region: str | None = None
    model: str | None = None
    usage_type: str | None = None
    operation: str | None = None
    inference_profile: str | None = None
    application: str | None = None
    cost_allocation_tags: dict[str, str] = Field(default_factory=dict)
    category: CostCategory = CostCategory.UNKNOWN
    usage_mode: UsageMode = UsageMode.UNKNOWN
    token_kind: TokenKind = TokenKind.UNKNOWN
    basis: CostBasis
    evidence_source: CostEvidenceSource
    amount_usd: float
    usage_quantity: float | None = None
    usage_unit: str | None = None
    currency: str = "USD"
    attributes: dict[str, Any] = Field(default_factory=dict)


class PriceAvailability(StrEnum):
    VERIFIED = "verified"
    MISSING = "missing"


class ModelPriceRate(BaseModel):
    """One verified price row from AWS Pricing (or explicit MISSING)."""

    model_config = ConfigDict(extra="forbid")

    catalog_version: str
    service_code: str
    region: str
    model_id: str
    model_version: str | None = None
    inference_tier: str | None = None
    unit: str
    rate_usd: float | None = None
    availability: PriceAvailability
    cache_read_rate_usd: float | None = None
    cache_write_rate_usd: float | None = None
    context_threshold_tokens: int | None = None
    context_rate_usd: float | None = None
    effective_start: date | None = None
    effective_end: date | None = None
    sku: str | None = None
    source: str = "aws_pricing_api"
    raw_attributes: dict[str, Any] = Field(default_factory=dict)
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class InvocationCostEstimate(BaseModel):
    """Estimated cost for one invocation using verified model billing semantics."""

    model_config = ConfigDict(extra="forbid")

    estimate_id: str
    model_id: str
    region: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    estimated_usd: float | None = None
    input_cost_usd: float | None = None
    output_cost_usd: float | None = None
    cache_read_cost_usd: float | None = None
    cache_write_cost_usd: float | None = None
    inference_tier: str | None = None
    pricing_catalog_version: str | None = None
    basis: CostBasis = CostBasis.ESTIMATED
    price_availability: PriceAvailability
    missing_rate_fields: list[str] = Field(default_factory=list)
    evidence_source: CostEvidenceSource = CostEvidenceSource.INVOCATION_ESTIMATE
    notes: str | None = None


class ReconciliationRow(BaseModel):
    """Compare estimated vs actual at a compatible aggregation level."""

    model_config = ConfigDict(extra="forbid")

    grain_key: str
    actual_usd: float | None = None
    estimated_usd: float | None = None
    delta_usd: float | None = None
    delta_pct: float | None = None
    status: MissingDataState
    notes: str | None = None


class CostAnomaly(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anomaly_id: str
    anomaly_type: str
    severity: str
    message: str
    amount_usd: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class CostForecastPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period_start: date
    period_end: date
    forecast_usd: float | None = None
    lower_bound_usd: float | None = None
    upper_bound_usd: float | None = None
    source: str
    status: MissingDataState
    reason: str | None = None


class FinOpsSnapshot(BaseModel):
    """Timestamped Bedrock FinOps analytics snapshot."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    state: MissingDataState
    line_items: list[CostLineItem] = Field(default_factory=list)
    price_rates: list[ModelPriceRate] = Field(default_factory=list)
    estimates: list[InvocationCostEstimate] = Field(default_factory=list)
    reconciliations: list[ReconciliationRow] = Field(default_factory=list)
    anomalies: list[CostAnomaly] = Field(default_factory=list)
    forecasts: list[CostForecastPoint] = Field(default_factory=list)
    metrics: dict[str, float] = Field(default_factory=dict)
    summary: str = ""
    dedup_report: dict[str, Any] = Field(default_factory=dict)
