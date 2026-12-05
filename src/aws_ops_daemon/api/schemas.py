"""API response schemas."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    """Application health response."""

    model_config = ConfigDict(extra="forbid")

    status: str
    app_name: str


class ConfigStatusResponse(BaseModel):
    """Operational configuration posture surfaced via API."""

    model_config = ConfigDict(extra="forbid")

    read_only: bool
    allow_llm_invocations: bool
    enabled_accounts: int
    default_region: str


class LensStatusItem(BaseModel):
    """Status for one lens domain."""

    model_config = ConfigDict(extra="forbid")

    lens: str
    collector_stub: bool
    analytics_stub: bool
    recommendation_stub: bool


class StatusResponse(BaseModel):
    """High-level scaffold status response."""

    model_config = ConfigDict(extra="forbid")

    lenses: list[LensStatusItem]


class InventorySummaryResponse(BaseModel):
    """Latest inventory snapshot summary."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str | None = None
    created_at: str | None = None
    state: str | None = None
    summary: dict[str, object] | None = None
    message: str | None = None


class FinOpsSummaryResponse(BaseModel):
    """Latest Bedrock FinOps snapshot summary."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str | None = None
    created_at: str | None = None
    state: str | None = None
    summary: str | None = None
    metrics: dict[str, float] | None = None
    message: str | None = None


class LatencySummaryResponse(BaseModel):
    """Latest latency / model-performance snapshot summary."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str | None = None
    created_at: str | None = None
    state: str | None = None
    summary: str | None = None
    metrics: dict[str, float] | None = None
    message: str | None = None


class PromptAnalyticsSummaryResponse(BaseModel):
    """Latest prompt / invocation-log analytics snapshot summary."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str | None = None
    created_at: str | None = None
    state: str | None = None
    summary: str | None = None
    metrics: dict[str, float] | None = None
    message: str | None = None


class RagAnalyticsSummaryResponse(BaseModel):
    """Latest Knowledge Base / RAG analytics snapshot summary."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str | None = None
    created_at: str | None = None
    state: str | None = None
    summary: str | None = None
    metrics: dict[str, float] | None = None
    message: str | None = None


class StorageOptimizationSummaryResponse(BaseModel):
    """Latest AI storage optimization snapshot summary."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str | None = None
    created_at: str | None = None
    state: str | None = None
    summary: str | None = None
    metrics: dict[str, float] | None = None
    message: str | None = None


class AgentOpsSummaryResponse(BaseModel):
    """Latest AgentOps execution analytics snapshot summary."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str | None = None
    created_at: str | None = None
    state: str | None = None
    summary: str | None = None
    metrics: dict[str, float] | None = None
    message: str | None = None


class RecommendationEvaluateRequest(BaseModel):
    """Request body for deterministic recommendation evaluation."""

    model_config = ConfigDict(extra="forbid")

    account_id: str | None = None
    environment: str | None = None
    measurement_period: str | None = None
    metrics: dict[str, float] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)
    include_what_if: bool = True


class RecommendationEvaluateResponse(BaseModel):
    """Ranked recommendation report summary (projected savings only)."""

    model_config = ConfigDict(extra="forbid")

    report_id: str
    ruleset_id: str
    ruleset_version: str
    state: str
    summary: str
    finding_count: int
    total_raw_projected_savings_usd: float | None = None
    total_allocated_savings_usd: float | None = None
    double_counting_prevented: bool
    auto_applied: bool
    savings_guaranteed: bool = False
    findings: list[dict[str, object]] = Field(default_factory=list)
    what_if_results: list[dict[str, object]] = Field(default_factory=list)
    metrics: dict[str, float] | None = None
    notes: list[str] = Field(default_factory=list)


class RecommendationRulesetResponse(BaseModel):
    """Metadata for the loaded recommendation ruleset."""

    model_config = ConfigDict(extra="forbid")

    ruleset_id: str
    version: str
    rule_count: int
    rule_ids: list[str]
    conservative_factor: float
    prevent_double_counting: bool
    auto_apply_remediations: bool
    claim_guaranteed_savings: bool
