"""Typed models for deterministic recommendation findings and what-if results."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.schemas.common import MissingDataState


class ConfidenceLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ImplementationEffort(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class OperationalRisk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class FindingSeverity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class SavingsBasis(StrEnum):
    PROJECTED_RANGE = "projected_range"
    # Explicitly not guaranteed — used in copy and validators.


class RecommendationFinding(BaseModel):
    """A single deterministic recommendation finding."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str
    rule_id: str
    ruleset_version: str
    severity: FindingSeverity
    title: str
    account_id: str | None = None
    environment: str | None = None
    affected_resource: str | None = None
    affected_application: str | None = None
    affected_model: str | None = None
    lens: str | None = None
    observed_evidence: dict[str, Any] = Field(default_factory=dict)
    measurement_period: str | None = None
    calculation_method: str
    root_cause_hypothesis: str
    current_estimated_cost_usd: float | None = None
    projected_savings_usd_low: float | None = None
    projected_savings_usd_high: float | None = None
    allocated_savings_usd: float | None = None
    savings_basis: SavingsBasis = SavingsBasis.PROJECTED_RANGE
    savings_guaranteed: bool = False
    unsupported_conclusion: bool = False
    confidence: ConfidenceLevel
    implementation_effort: ImplementationEffort
    operational_risk: OperationalRisk
    latency_impact: str | None = None
    quality_risks: list[str] = Field(default_factory=list)
    security_risks: list[str] = Field(default_factory=list)
    remediation_steps: list[str] = Field(default_factory=list)
    code_or_config_changes: list[str] = Field(default_factory=list)
    validation_plan: list[str] = Field(default_factory=list)
    rollback_plan: list[str] = Field(default_factory=list)
    savings_groups: list[str] = Field(default_factory=list)
    rank_score: float | None = None
    notes: list[str] = Field(default_factory=list)


class WhatIfScenarioKind(StrEnum):
    MODEL_SUBSTITUTION = "model_substitution"
    INPUT_TOKEN_REDUCTION = "input_token_reduction"
    OUTPUT_TOKEN_REDUCTION = "output_token_reduction"
    PROMPT_CACHING = "prompt_caching"
    REDUCED_AGENT_INVOCATIONS = "reduced_agent_invocations"
    RAG_CONTEXT_REDUCTION = "rag_context_reduction"


class WhatIfScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: WhatIfScenarioKind
    # Relative reductions in [0, 1], e.g. 0.2 = 20% reduction.
    reduction_fraction: float = Field(default=0.2, ge=0.0, le=0.9)
    # For model substitution: multiply current model spend by this factor (<1 cheaper).
    substitute_cost_factor: float = Field(default=0.6, ge=0.05, le=1.0)
    # Cache hit rate assumption for prompt caching scenario.
    cache_hit_rate: float = Field(default=0.4, ge=0.0, le=0.95)
    baseline_spend_usd: float | None = None
    metric_overrides: dict[str, float] = Field(default_factory=dict)


class WhatIfScenarioResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: WhatIfScenarioKind
    baseline_spend_usd: float | None = None
    projected_spend_usd: float | None = None
    projected_savings_usd_low: float | None = None
    projected_savings_usd_high: float | None = None
    conservative_factor: float
    savings_guaranteed: bool = False
    assumptions: list[str] = Field(default_factory=list)
    overlapping_finding_ids: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class RankedRecommendationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    ruleset_id: str
    ruleset_version: str
    state: MissingDataState
    findings: list[RecommendationFinding] = Field(default_factory=list)
    what_if_results: list[WhatIfScenarioResult] = Field(default_factory=list)
    total_raw_projected_savings_usd: float | None = None
    total_allocated_savings_usd: float | None = None
    double_counting_prevented: bool = True
    auto_applied: bool = False
    metrics: dict[str, float] = Field(default_factory=dict)
    summary: str = ""
    notes: list[str] = Field(default_factory=list)
