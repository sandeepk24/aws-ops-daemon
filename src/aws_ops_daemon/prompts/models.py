"""Typed models for secure Bedrock invocation-log analytics."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aws_ops_daemon.schemas.common import MissingDataState


class InvocationOperation(StrEnum):
    CONVERSE = "Converse"
    CONVERSE_STREAM = "ConverseStream"
    INVOKE_MODEL = "InvokeModel"
    INVOKE_MODEL_WITH_RESPONSE_STREAM = "InvokeModelWithResponseStream"
    UNKNOWN = "Unknown"


class PrincipalKind(StrEnum):
    """How an IAM principal should be interpreted for attribution."""

    IAM_USER = "iam_user"
    SHARED_ROLE = "shared_role"
    ASSUMED_ROLE = "assumed_role"
    SERVICE = "service"
    UNKNOWN = "unknown"


class LogSourceKind(StrEnum):
    CLOUDWATCH_LOGS = "cloudwatch_logs"
    S3 = "s3"
    SYNTHETIC = "synthetic"


class UntrustedContentPolicy(StrEnum):
    """Persistence policy for prompt/response bodies."""

    REDACTED_ONLY = "redacted_only"
    FINGERPRINT_ONLY = "fingerprint_only"
    RAW_ALLOWED = "raw_allowed"  # only when persist_raw_content=true


class NormalizedInvocationRecord(BaseModel):
    """Normalized invocation-log record with raw content stripped by default.

    Prompt/response bodies are treated as untrusted data. Persisted rows keep
    fingerprints, lengths, and structural counters — never raw text unless an
    explicit unsafe flag enables ``raw_content_persisted``.
    """

    model_config = ConfigDict(extra="forbid")

    record_id: str
    request_id: str | None = None
    model_id: str | None = None
    operation: InvocationOperation = InvocationOperation.UNKNOWN
    timestamp: datetime
    account_id: str | None = None
    region: str | None = None
    principal_arn: str | None = None
    principal_kind: PrincipalKind = PrincipalKind.UNKNOWN
    principal_fingerprint: str | None = None
    application: str | None = None
    request_metadata: dict[str, str] = Field(default_factory=dict)
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    latency_ms: float | None = None
    system_prompt_chars: int | None = None
    history_message_count: int | None = None
    history_chars: int | None = None
    user_prompt_chars: int | None = None
    output_chars: int | None = None
    tool_definition_count: int | None = None
    tool_result_chars: int | None = None
    rag_context_chars: int | None = None
    prompt_fingerprint: str | None = None
    prompt_prefix_fingerprint: str | None = None
    prompt_template_fingerprint: str | None = None
    full_request_fingerprint: str | None = None
    estimated_usd: float | None = None
    estimated_usd_status: MissingDataState = MissingDataState.MISSING
    source_kind: LogSourceKind
    source_location: str | None = None
    schema_adapter: str | None = None
    content_policy: UntrustedContentPolicy = UntrustedContentPolicy.FINGERPRINT_ONLY
    redacted_preview: str | None = None
    raw_content_persisted: bool = False
    parse_warnings: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)

    @field_validator("redacted_preview")
    @classmethod
    def _preview_must_look_redacted(cls, value: str | None) -> str | None:
        if value is None:
            return value
        # Guardrail: persisted preview must not look like a full prompt dump.
        if len(value) > 256:
            return value[:250] + "…"
        return value


class ExpensivePromptFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str
    prompt_template_fingerprint: str | None = None
    prompt_fingerprint: str | None = None
    model_id: str | None = None
    application: str | None = None
    invocation_count: int
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_estimated_usd: float | None = None
    avg_latency_ms: float | None = None
    rank_basis: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class SpenderAttribution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grain_key: str
    subject_kind: str  # principal_fingerprint | application
    subject: str
    principal_kind: PrincipalKind | None = None
    invocation_count: int
    total_estimated_usd: float | None = None
    total_tokens: int = 0
    identity_inference: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class GrowthFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str
    growth_type: str  # system_prompt_size | conversation_history
    subject: str
    max_value: float
    median_value: float | None = None
    threshold: float
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class DuplicatePromptFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str
    fingerprint: str
    fingerprint_kind: str  # full_request | prompt | prefix
    occurrence_count: int
    model_id: str | None = None
    application: str | None = None
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class ContextBloatFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str
    bloat_type: str  # tools | tool_results | output | rag_context
    subject: str
    value: float
    threshold: float
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class DistributionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_name: str
    sample_count: int
    p50: float | None = None
    p95: float | None = None
    p99: float | None = None
    mean: float | None = None
    status: MissingDataState = MissingDataState.AVAILABLE
    notes: str | None = None


class CoverageReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    records_parsed: int = 0
    records_failed: int = 0
    missing_request_id: int = 0
    missing_model_id: int = 0
    missing_principal: int = 0
    missing_token_counts: int = 0
    missing_latency: int = 0
    missing_application_tag: int = 0
    unattributed_estimated_cost_records: int = 0
    sources_configured: int = 0
    sources_missing_logs: int = 0
    denied_s3_destinations: int = 0
    notes: list[str] = Field(default_factory=list)


class PromptAnalyticsSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    state: MissingDataState
    records: list[NormalizedInvocationRecord] = Field(default_factory=list)
    expensive_prompts: list[ExpensivePromptFinding] = Field(default_factory=list)
    top_spenders: list[SpenderAttribution] = Field(default_factory=list)
    growth_findings: list[GrowthFinding] = Field(default_factory=list)
    duplicates: list[DuplicatePromptFinding] = Field(default_factory=list)
    context_bloat: list[ContextBloatFinding] = Field(default_factory=list)
    distributions: list[DistributionSummary] = Field(default_factory=list)
    coverage: CoverageReport = Field(default_factory=CoverageReport)
    metrics: dict[str, float] = Field(default_factory=dict)
    summary: str = ""
    errors: list[str] = Field(default_factory=list)
