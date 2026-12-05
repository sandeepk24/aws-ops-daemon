"""Typed models for AgentOps execution-graph analytics."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.schemas.common import MissingDataState


class SpanKind(StrEnum):
    MODEL = "model"
    TOOL = "tool"
    PLANNER = "planner"
    SUPERVISOR = "supervisor"
    AGENT = "agent"
    RETRY = "retry"
    RETRIEVAL = "retrieval"
    COMMUNICATION = "communication"
    OTHER = "other"
    UNKNOWN = "unknown"


class TraceCompleteness(StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    PARTIAL = "partial"
    UNKNOWN = "unknown"


class FindingCategory(StrEnum):
    EXCESSIVE_MODEL_INVOCATIONS = "excessive_model_invocations"
    REPEATED_TOOL_CALLS = "repeated_tool_calls"
    EXECUTION_LOOP = "execution_loop"
    RETRY_AMPLIFICATION = "retry_amplification"
    UNNECESSARY_PLANNER = "unnecessary_planner"
    UNNECESSARY_SUPERVISOR = "unnecessary_supervisor"
    MULTI_AGENT_OVERHEAD = "multi_agent_overhead"
    SEQUENTIAL_INDEPENDENT = "sequential_independent"
    LARGE_TOOL_RESULT = "large_tool_result"
    FAILED_WITH_TOKEN_COST = "failed_with_token_cost"
    LONG_RUNNING_SESSION = "long_running_session"


class AgentSpanRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    span_id: str
    trace_id: str
    parent_span_id: str | None = None
    name: str
    kind: SpanKind = SpanKind.UNKNOWN
    start_time: datetime | None = None
    end_time: datetime | None = None
    duration_ms: float | None = None
    status: str | None = None
    success: bool | None = None
    agent_id: str | None = None
    session_id: str | None = None
    model_id: str | None = None
    tool_name: str | None = None
    tool_arguments_fingerprint: str | None = None
    tool_result_chars: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_usd: float | None = None
    account_id: str | None = None
    region: str | None = None
    source: str = "unknown"
    attributes: dict[str, Any] = Field(default_factory=dict)


class ExecutionEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_span_id: str | None
    child_span_id: str
    relationship: str = "parent_child"
    confirmed: bool = True


class AgentExecutionGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str
    root_span_ids: list[str] = Field(default_factory=list)
    spans: list[AgentSpanRecord] = Field(default_factory=list)
    edges: list[ExecutionEdge] = Field(default_factory=list)
    completeness: TraceCompleteness = TraceCompleteness.UNKNOWN
    missing_parent_span_ids: list[str] = Field(default_factory=list)
    orphan_span_ids: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ExecutionCostMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str
    total_estimated_usd: float | None = None
    successful_task: bool | None = None
    cost_per_successful_task_usd: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    tokens_per_iteration: float | None = None
    iteration_count: int | None = None
    critical_path_latency_ms: float | None = None
    total_latency_ms: float | None = None
    cost_basis: str = "estimated"
    cost_status: MissingDataState = MissingDataState.MISSING
    notes: list[str] = Field(default_factory=list)


class AgentFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str
    category: FindingCategory
    trace_id: str
    title: str
    summary: str
    severity: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class WaterfallSpan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    span_id: str
    parent_span_id: str | None = None
    name: str
    kind: SpanKind
    offset_ms: float
    duration_ms: float
    depth: int = 0
    incomplete: bool = False


class ExecutionWaterfall(BaseModel):
    """Visual waterfall for one reconstructed execution (no fabricated spans)."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str
    completeness: TraceCompleteness
    total_duration_ms: float | None = None
    spans: list[WaterfallSpan] = Field(default_factory=list)
    mermaid: str | None = None
    notes: list[str] = Field(default_factory=list)


class AgentDependencyGraph(BaseModel):
    """Agent/tool dependency graph for visualization."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)
    mermaid: str | None = None
    completeness: TraceCompleteness = TraceCompleteness.UNKNOWN
    notes: list[str] = Field(default_factory=list)


class AgentOpsRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendation_id: str
    category: str
    title: str
    summary: str
    severity: str
    quality_risks: list[str] = Field(default_factory=list)
    migration_requirements: list[str] = Field(default_factory=list)
    validation_steps: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class AgentOpsCoverageReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    traces_observed: int = 0
    complete_traces: int = 0
    incomplete_traces: int = 0
    spans_observed: int = 0
    insights_observed: int = 0
    fabricated_steps: int = 0
    notes: list[str] = Field(default_factory=list)


class AgentOpsSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    state: MissingDataState
    graphs: list[AgentExecutionGraph] = Field(default_factory=list)
    findings: list[AgentFinding] = Field(default_factory=list)
    costs: list[ExecutionCostMetrics] = Field(default_factory=list)
    waterfalls: list[ExecutionWaterfall] = Field(default_factory=list)
    dependency_graphs: list[AgentDependencyGraph] = Field(default_factory=list)
    recommendations: list[AgentOpsRecommendation] = Field(default_factory=list)
    coverage: AgentOpsCoverageReport = Field(default_factory=AgentOpsCoverageReport)
    metrics: dict[str, float] = Field(default_factory=dict)
    summary: str = ""
    errors: list[str] = Field(default_factory=list)
