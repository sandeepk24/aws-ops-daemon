"""Versioned YAML rule schema for the deterministic recommendation engine."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aws_ops_daemon.recommendations.engine.models import (
    ConfidenceLevel,
    FindingSeverity,
    ImplementationEffort,
    OperationalRisk,
)


class MetricPredicate(BaseModel):
    """Compare a context metric against a threshold."""

    model_config = ConfigDict(extra="forbid")

    metric: str
    op: Literal["gt", "gte", "lt", "lte", "eq", "exists"]
    value: float | None = None

    @model_validator(mode="after")
    def value_required_unless_exists(self) -> "MetricPredicate":
        if self.op != "exists" and self.value is None:
            raise ValueError(f"predicate for {self.metric} requires value unless op=exists")
        return self


class SavingsEstimateSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Fraction of current_cost_metric assumed recoverable before conservative_factor.
    savings_fraction_low: float = Field(ge=0.0, le=1.0)
    savings_fraction_high: float = Field(ge=0.0, le=1.0)
    cost_metric: str
    # Optional absolute floor when cost_metric missing.
    fallback_cost_usd: float | None = None

    @model_validator(mode="after")
    def ordered_fractions(self) -> "SavingsEstimateSpec":
        if self.savings_fraction_low > self.savings_fraction_high:
            raise ValueError("savings_fraction_low must be <= savings_fraction_high")
        return self


class RecommendationRuleDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    lens: str
    severity: FindingSeverity
    enabled: bool = True
    when_all: list[MetricPredicate] = Field(default_factory=list)
    when_any: list[MetricPredicate] = Field(default_factory=list)
    account_metric: str | None = None
    resource_metric_label: str | None = None
    application_label_key: str = "top_application"
    model_label_key: str = "top_model"
    measurement_period_key: str = "measurement_period"
    root_cause_hypothesis: str
    savings: SavingsEstimateSpec
    savings_groups: list[str] = Field(default_factory=list)
    confidence: ConfidenceLevel
    implementation_effort: ImplementationEffort
    operational_risk: OperationalRisk
    latency_impact: str | None = None
    quality_risks: list[str] = Field(default_factory=list)
    security_risks: list[str] = Field(default_factory=list)
    remediation_steps: list[str] = Field(default_factory=list)
    # Developer-ready code/config change hints (paths, API fields, SDK knobs).
    code_or_config_changes: list[str] = Field(default_factory=list)
    validation_plan: list[str] = Field(default_factory=list)
    rollback_plan: list[str] = Field(default_factory=list)
    evidence_metrics: list[str] = Field(default_factory=list)
    # Human-readable formula describing how projected savings were derived.
    calculation_method: str = (
        "projected_savings = current_cost_metric * savings_fraction_range * conservative_factor; "
        "allocated via exclusivity-group budget; never guaranteed"
    )
    # Require at least one evidence metric to be present in context or skip the finding.
    require_measurable_evidence: bool = True


class RecommendationRuleset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ruleset_id: str
    version: str
    description: str | None = None
    conservative_factor: float = Field(default=0.7, ge=0.1, le=1.0)
    exclusivity_groups: dict[str, list[str]] = Field(default_factory=dict)
    # Maps exclusivity group -> max fraction of shared baseline that can be claimed.
    group_budget_fractions: dict[str, float] = Field(default_factory=dict)
    rules: list[RecommendationRuleDefinition] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_rule_ids(self) -> "RecommendationRuleset":
        ids = [rule.id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("ruleset contains duplicate rule ids")
        return self


class RecommendationContext(BaseModel):
    """Lens metrics and attribution context fed into the engine (no AWS calls)."""

    model_config = ConfigDict(extra="forbid")

    account_id: str | None = None
    environment: str | None = None
    measurement_period: str | None = None
    metrics: dict[str, float] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)
    lens_summaries: dict[str, str] = Field(default_factory=dict)
    extra: dict[str, Any] = Field(default_factory=dict)
