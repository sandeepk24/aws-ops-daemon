"""API response schemas."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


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
