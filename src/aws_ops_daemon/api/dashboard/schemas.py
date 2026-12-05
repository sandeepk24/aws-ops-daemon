"""Typed dashboard view payloads for the AI Lens UI."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class DataProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["live", "synthetic_demo"] = "live"
    demo_label: str | None = None
    notes: list[str] = Field(default_factory=list)


class CostAmount(BaseModel):
    """Explicitly labeled cost figure."""

    model_config = ConfigDict(extra="forbid")

    amount_usd: float | None = None
    basis: Literal["actual", "estimated", "allocated", "unattributed", "projected", "missing"] = (
        "missing"
    )
    label: str


class MissingDataBanner(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["AVAILABLE", "PARTIAL", "MISSING", "ERROR"]
    message: str


class TrendPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: str
    actual_usd: float | None = None
    estimated_usd: float | None = None
    invocations: float | None = None


class TableColumn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    sortable: bool = True


class PaginatedTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    columns: list[TableColumn]
    rows: list[dict[str, Any]]
    page: int
    page_size: int
    total_rows: int
    sort_by: str
    sort_dir: str


class WaterfallSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    start_ms: float
    duration_ms: float
    category: str | None = None


class DashboardEnvelope(BaseModel):
    """Common wrapper for every dashboard view."""

    model_config = ConfigDict(extra="forbid")

    view: str
    title: str
    provenance: DataProvenance
    missing: MissingDataBanner | None = None
    filters_applied: dict[str, Any] = Field(default_factory=dict)
    kpis: list[CostAmount] = Field(default_factory=list)
    trends: list[TrendPoint] = Field(default_factory=list)
    table: PaginatedTable | None = None
    waterfalls: list[list[WaterfallSegment]] = Field(default_factory=list)
    comparisons: list[dict[str, Any]] = Field(default_factory=list)
    graph: dict[str, Any] | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class FilterOptionsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accounts: list[str] = Field(default_factory=list)
    regions: list[str] = Field(default_factory=list)
    environments: list[str] = Field(default_factory=list)
    applications: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    user_fingerprints: list[str] = Field(default_factory=list)
    provenance: DataProvenance


class AuthMeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str
    role: str
    auth_enabled: bool
    prompt_analytics_allowed: bool
    demo_mode_configured: bool


class ExportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: str
    format: Literal["csv", "json", "markdown"]
    content_type: str
    filename: str
    body: str
    provenance: DataProvenance
