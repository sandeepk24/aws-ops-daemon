"""Typed configuration models for aws-ops-daemon."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FORBIDDEN_STATIC_CREDENTIAL_KEYS = {
    "aws_access_key_id",
    "aws_secret_access_key",
    "aws_session_token",
    "access_key_id",
    "secret_access_key",
    "session_token",
}


class DeploymentEnvironment(StrEnum):
    """Supported application environments."""

    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    """Supported application log levels."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class AppSettings(BaseModel):
    """General application settings."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    env: DeploymentEnvironment = DeploymentEnvironment.DEVELOPMENT
    log_level: LogLevel = LogLevel.INFO
    read_only: bool = True
    allow_llm_invocations: bool = False

    @model_validator(mode="after")
    def validate_safety_relationship(self) -> "AppSettings":
        if self.allow_llm_invocations and self.read_only:
            return self
        if self.allow_llm_invocations and not self.read_only:
            return self
        return self


class StorageSettings(BaseModel):
    """Storage configuration."""

    model_config = ConfigDict(extra="forbid")

    sqlite_path: Path


class AwsAccountConfig(BaseModel):
    """An AWS account target resolved via the host credential chain plus STS."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    account_id: str = Field(pattern=r"^\d{12}$")
    role_arn: str = Field(pattern=r"^arn:aws(-[a-z]+)?:iam::\d{12}:role\/[\w+=,.@\-_/]+$")
    external_id: str | None = None
    regions: list[str] = Field(min_length=1)
    enabled: bool = True

    @field_validator("regions")
    @classmethod
    def validate_regions(cls, value: list[str]) -> list[str]:
        normalized = [region.strip() for region in value if region.strip()]
        if not normalized:
            msg = "at least one non-empty AWS region is required"
            raise ValueError(msg)
        return normalized


class AwsCollectionSettings(BaseModel):
    """Incremental collection defaults."""

    model_config = ConfigDict(extra="forbid")

    incremental: bool = True
    default_lookback_hours: int = Field(default=24, ge=1, le=24 * 30)
    max_parallel_accounts: int = Field(default=2, ge=1, le=32)
    max_parallel_regions: int = Field(default=2, ge=1, le=64)


class AwsSettings(BaseModel):
    """AWS topology and collection behavior."""

    model_config = ConfigDict(extra="forbid")

    default_region: str = Field(min_length=1)
    accounts: list[AwsAccountConfig] = Field(default_factory=list)
    collection: AwsCollectionSettings = Field(default_factory=AwsCollectionSettings)

    @model_validator(mode="after")
    def require_enabled_account(self) -> "AwsSettings":
        if not any(account.enabled for account in self.accounts):
            msg = "at least one AWS account must be enabled"
            raise ValueError(msg)
        return self


class FeatureFlags(BaseModel):
    """Feature flags for lens domains."""

    model_config = ConfigDict(extra="forbid")

    bedrock_finops: bool = True
    agentops: bool = True
    prompt_analytics: bool = True
    rag_optimization: bool = True
    latency_analysis: bool = True
    storage_optimization: bool = True


class ApiSettings(BaseModel):
    """HTTP server and dashboard API settings.

    API tokens are never stored in YAML. Load them from the
    ``AWS_OPS_DAEMON_API_TOKENS`` environment variable (JSON array of
    ``{username, token, role}`` objects) when ``auth_enabled`` is true.
    """

    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = Field(default=8080, ge=1, le=65535)
    auth_enabled: bool = False
    # Separately labeled synthetic demo responses (never mixed into unlabeled real data).
    demo_mode: bool = False
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )
    default_page_size: int = Field(default=25, ge=1, le=200)
    max_page_size: int = Field(default=200, ge=1, le=1000)


class CurAthenaSettings(BaseModel):
    """Optional CUR / CUR 2.0 Athena dataset configuration."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    cur_version: str = Field(default="CUR_2_0", pattern=r"^(CUR_1_0|CUR_2_0)$")
    workgroup: str | None = None
    # Identifiers are interpolated into Athena SQL — restrict to safe characters only.
    database: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_]{1,255}$")
    table: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_]{1,255}$")
    output_s3_uri: str | None = None
    catalog: str = Field(default="AwsDataCatalog", pattern=r"^[A-Za-z0-9_]{1,255}$")
    query_timeout_seconds: int = Field(default=120, ge=10, le=3600)
    max_queries_per_run: int = Field(default=20, ge=1, le=200)
    max_scanned_bytes_per_run: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def require_athena_fields_when_enabled(self) -> "CurAthenaSettings":
        if not self.enabled:
            return self
        missing = [
            name
            for name, value in {
                "workgroup": self.workgroup,
                "database": self.database,
                "table": self.table,
                "output_s3_uri": self.output_s3_uri,
            }.items()
            if not value
        ]
        if missing:
            msg = f"finops.cur_athena.enabled requires: {', '.join(missing)}"
            raise ValueError(msg)
        if self.output_s3_uri and not self.output_s3_uri.startswith("s3://"):
            raise ValueError("finops.cur_athena.output_s3_uri must be an s3:// URI")
        return self


class FinOpsSettings(BaseModel):
    """Bedrock FinOps collection and analytics settings."""

    model_config = ConfigDict(extra="forbid")

    cost_explorer_enabled: bool = True
    pricing_api_enabled: bool = True
    pricing_region: str = "us-east-1"
    pricing_service_codes: list[str] = Field(
        default_factory=lambda: ["AmazonBedrock", "AmazonBedrockService"]
    )
    granularities: list[str] = Field(default_factory=lambda: ["DAILY", "MONTHLY"])
    cost_allocation_tag_keys: list[str] = Field(
        default_factory=lambda: ["Application", "application", "Environment", "Team"]
    )
    group_by_dimensions: list[str] = Field(
        default_factory=lambda: [
            "LINKED_ACCOUNT",
            "REGION",
            "USAGE_TYPE",
            "OPERATION",
        ]
    )
    bedrock_service_filter_values: list[str] = Field(
        default_factory=lambda: [
            "Amazon Bedrock",
            "AmazonBedrock",
            "Amazon Bedrock AgentCore",
        ]
    )
    anomaly_growth_pct_threshold: float = Field(default=35.0, ge=0.0)
    idle_provisioned_utilization_threshold: float = Field(default=0.15, ge=0.0, le=1.0)
    expensive_model_share_pct_threshold: float = Field(default=40.0, ge=0.0)
    forecast_months: int = Field(default=1, ge=1, le=12)
    max_cost_explorer_requests_per_run: int = Field(default=40, ge=1, le=500)
    # Refuse to treat Price List rows older than this as fresh for estimates.
    pricing_max_age_hours: int = Field(default=24 * 7, ge=1, le=24 * 90)
    # Substring matchers for premium vs standard model spend classification (not prices).
    premium_model_id_substrings: list[str] = Field(
        default_factory=lambda: [
            "opus",
            "claude-3-opus",
            "claude-opus",
            "sonnet-4",
            "nova-pro",
            "nova-premier",
        ]
    )
    standard_model_id_substrings: list[str] = Field(
        default_factory=lambda: [
            "haiku",
            "lite",
            "instant",
            "nova-micro",
            "nova-lite",
            "titan-text-lite",
        ]
    )
    cur_athena: CurAthenaSettings = Field(default_factory=CurAthenaSettings)


class LatencySettings(BaseModel):
    """CloudWatch metrics and model performance analytics settings.

    Preferred namespaces are discovery *candidates* only. Collectors must call
    ``ListMetrics`` / discover dimension combinations rather than assuming every
    model publishes identical telemetry.
    """

    model_config = ConfigDict(extra="forbid")

    cloudwatch_enabled: bool = True
    xray_spans_enabled: bool = False
    preferred_namespaces: list[str] = Field(
        default_factory=lambda: [
            "AWS/Bedrock",
            "AWS/Bedrock/AgentCore",
            "AWS/BedrockAgentCore",
            "AWS/Bedrock/KnowledgeBases",
            "AWS/Bedrock/KnowledgeBase",
        ]
    )
    metric_name_candidates: list[str] = Field(
        default_factory=lambda: [
            "Invocations",
            "InvocationLatency",
            "InvocationClientErrors",
            "InvocationServerErrors",
            "InvocationThrottles",
            "InputTokenCount",
            "OutputTokenCount",
            "CacheReadInputTokenCount",
            "CacheWriteInputTokenCount",
            "CacheReadTokenCount",
            "CacheWriteTokenCount",
            "TimeToFirstToken",
            "InvocationTimeToFirstByte",
            "ModelInvocationTotalTime",
            "ModelLatency",
            "RetrievalLatency",
            "NumberOfDataSourcesQueried",
            "KnowledgeBaseInvocations",
            "GetTokenUsage",
            "ConcurrentInvocations",
            "InvocationQuotaUtilization",
            "ModelInvocationThrottles",
            "ModelInvocationClientErrors",
            "ModelInvocationServerErrors",
        ]
    )
    max_query_window_hours: int = Field(default=24, ge=1, le=24 * 14)
    max_metric_queries_per_run: int = Field(default=120, ge=1, le=1000)
    max_datapoints_per_run: int = Field(default=20000, ge=100, le=500_000)
    get_metric_data_batch_size: int = Field(default=100, ge=1, le=500)
    period_seconds: int = Field(default=300, ge=60, le=86400)
    statistics: list[str] = Field(
        default_factory=lambda: ["Sum", "Average", "SampleCount", "Maximum"]
    )
    extended_statistics: list[str] = Field(default_factory=lambda: ["p50", "p95", "p99"])
    incremental: bool = True
    high_latency_p95_ms_threshold: float = Field(default=5000.0, ge=0.0)
    high_error_rate_threshold: float = Field(default=0.05, ge=0.0, le=1.0)
    high_throttle_rate_threshold: float = Field(default=0.02, ge=0.0, le=1.0)
    bottleneck_share_threshold: float = Field(default=0.35, ge=0.0, le=1.0)


class PromptS3Destination(BaseModel):
    """An approved S3 destination for Bedrock model invocation logs."""

    model_config = ConfigDict(extra="forbid")

    bucket: str = Field(min_length=3)
    key_prefix: str = ""
    region: str | None = None


class PromptAnalyticsSettings(BaseModel):
    """Secure Bedrock invocation-log analytics settings.

    Raw prompts/responses are never persisted by default. HMAC fingerprinting
    keys must come from the environment (not static config credentials).
    """

    model_config = ConfigDict(extra="forbid")

    cloudwatch_logs_enabled: bool = True
    s3_logs_enabled: bool = True
    cloudwatch_log_group_names: list[str] = Field(default_factory=list)
    approved_s3_destinations: list[PromptS3Destination] = Field(default_factory=list)
    discover_from_inventory_logging_config: bool = True
    max_query_window_hours: int = Field(default=24, ge=1, le=24 * 14)
    max_log_events_per_run: int = Field(default=5000, ge=1, le=200_000)
    max_s3_objects_per_run: int = Field(default=100, ge=1, le=10_000)
    filter_log_events_page_size: int = Field(default=1000, ge=1, le=10000)
    incremental: bool = True
    persist_raw_content: bool = False
    # Metadata-only analysis by default. When true, redacted previews may be
    # produced during parse for authorized inspection — raw bodies are still
    # never persisted unless persist_raw_content is also true.
    allow_content_inspection: bool = False
    hmac_key_env_var: str = "AWS_OPS_DAEMON_PROMPT_HMAC_KEY"
    # When false (default), missing HMAC env var is a hard error — no predictable fallback.
    allow_insecure_hmac_fallback: bool = False
    fingerprint_prefix_chars: int = Field(default=512, ge=32, le=8192)
    expensive_prompt_top_n: int = Field(default=25, ge=1, le=500)
    expensive_user_top_n: int = Field(default=25, ge=1, le=500)
    expensive_application_top_n: int = Field(default=25, ge=1, le=500)
    duplicate_similarity_min_count: int = Field(default=2, ge=2, le=1000)
    excessive_output_tokens_threshold: int = Field(default=4000, ge=1)
    excessive_tool_definitions_threshold: int = Field(default=20, ge=1)
    excessive_tool_result_chars_threshold: int = Field(default=50_000, ge=1)
    large_rag_context_chars_threshold: int = Field(default=40_000, ge=1)
    system_prompt_growth_chars_threshold: int = Field(default=8_000, ge=1)
    history_message_count_threshold: int = Field(default=40, ge=1)
    excessive_model_calls_per_session_threshold: int = Field(default=8, ge=2, le=10_000)
    abnormal_user_token_multiplier: float = Field(default=3.0, ge=1.5, le=100.0)
    attach_pricing_estimates: bool = True


class RagEvaluationSettings(BaseModel):
    """Optional authorized RAG evaluation (disabled by default).

    Never runs RetrieveAndGenerate. Retrieve is allowed only when explicitly
    authorized with an approved dataset and a hard query budget.
    Answer scoring requiring LLM calls also needs ``app.allow_llm_invocations``.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    allow_retrieve: bool = False
    allow_answer_correctness_llm: bool = False
    approved_dataset_path: Path | None = None
    max_queries_per_run: int = Field(default=25, ge=1, le=500)
    top_k_values: list[int] = Field(default_factory=lambda: [3, 5, 10])
    knowledge_base_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_dataset_when_enabled(self) -> "RagEvaluationSettings":
        if self.enabled and self.approved_dataset_path is None:
            raise ValueError("rag.evaluation.enabled requires approved_dataset_path")
        if self.allow_retrieve and not self.enabled:
            raise ValueError("rag.evaluation.allow_retrieve requires evaluation.enabled")
        if self.allow_answer_correctness_llm and not self.enabled:
            raise ValueError("rag.evaluation.allow_answer_correctness_llm requires evaluation.enabled")
        return self


class RagSettings(BaseModel):
    """Knowledge Base / RAG analytics settings.

    Collectors discover configuration and analyze passive telemetry only.
    They must never call StartIngestionJob or RetrieveAndGenerate.
    """

    model_config = ConfigDict(extra="forbid")

    discover_knowledge_bases: bool = True
    discover_ingestion_jobs: bool = True
    cloudwatch_metrics_enabled: bool = True
    passive_logs_enabled: bool = True
    xray_traces_enabled: bool = False
    preferred_metric_namespaces: list[str] = Field(
        default_factory=lambda: [
            "AWS/Bedrock/KnowledgeBases",
            "AWS/Bedrock/KnowledgeBase",
            "AWS/Bedrock",
        ]
    )
    max_query_window_hours: int = Field(default=24 * 7, ge=1, le=24 * 30)
    max_ingestion_jobs_per_data_source: int = Field(default=50, ge=1, le=500)
    max_metric_queries_per_run: int = Field(default=120, ge=1, le=1000)
    max_log_events_per_run: int = Field(default=2000, ge=1, le=100_000)
    incremental: bool = True
    repeated_modification_threshold: int = Field(default=3, ge=2)
    empty_result_rate_threshold: float = Field(default=0.15, ge=0.0, le=1.0)
    retrieval_failure_rate_threshold: float = Field(default=0.05, ge=0.0, le=1.0)
    duplicate_chunk_rate_threshold: float = Field(default=0.2, ge=0.0, le=1.0)
    large_context_token_threshold: int = Field(default=4000, ge=1)
    excessive_top_k_threshold: int = Field(default=15, ge=1, le=1000)
    default_top_k_assumption: int | None = None
    # Optional model id used only to estimate RAG-context input-token USD via Pricing API.
    inference_model_id_for_context_cost: str | None = None
    correlate_with_prompt_analytics: bool = True
    attach_pricing_estimates: bool = True
    evaluation: RagEvaluationSettings = Field(default_factory=RagEvaluationSettings)


class StorageOptimizationSettings(BaseModel):
    """AI-related S3 and vector-store optimization settings.

    Prefer S3 Inventory and Storage Lens over full-bucket scans. Never download
    source documents unless explicitly authorized. Never modify or delete AWS
    resources. Never classify objects unused from LastModified alone.
    """

    model_config = ConfigDict(extra="forbid")

    use_inventory_snapshots: bool = True
    discover_from_live_apis: bool = True
    prefer_s3_inventory: bool = True
    prefer_storage_lens: bool = True
    allow_list_objects_sample: bool = False
    allow_download_inventory_reports: bool = True
    allow_download_source_documents: bool = False
    max_list_objects_sample: int = Field(default=200, ge=1, le=5000)
    max_multipart_uploads_listed: int = Field(default=100, ge=1, le=5000)
    max_inventory_report_objects: int = Field(default=20, ge=1, le=500)
    max_metric_queries_per_run: int = Field(default=120, ge=1, le=1000)
    max_query_window_hours: int = Field(default=24 * 14, ge=1, le=24 * 90)
    incremental: bool = True
    cloudwatch_metrics_enabled: bool = True
    include_invocation_log_buckets: bool = True
    include_knowledge_base_buckets: bool = True
    include_agentcore_linked_storage: bool = True
    idle_request_rate_threshold: float = Field(default=1.0, ge=0.0)
    oversized_utilization_threshold: float = Field(default=0.15, ge=0.0, le=1.0)
    noncurrent_version_bytes_threshold: int = Field(default=5_000_000_000, ge=0)
    incomplete_multipart_count_threshold: int = Field(default=10, ge=0)
    duplicate_group_min_size: int = Field(default=2, ge=2)
    require_dependency_validation_for_delete_recs: bool = True


class AgentOpsSettings(BaseModel):
    """Agent execution analytics settings.

    Reconstructs graphs from observed spans only. Incomplete traces are marked
    explicitly — missing agent steps are never fabricated. Cost figures from
    AgentCore/OTel spans are estimates and must not enter FinOps actual totals.
    """

    model_config = ConfigDict(extra="forbid")

    xray_traces_enabled: bool = True
    cloudwatch_logs_enabled: bool = True
    agentcore_insights_enabled: bool = True
    accept_provided_otel_spans: bool = True
    cloudwatch_log_group_names: list[str] = Field(default_factory=list)
    max_query_window_hours: int = Field(default=24, ge=1, le=24 * 14)
    max_traces_per_run: int = Field(default=100, ge=1, le=2000)
    max_log_events_per_run: int = Field(default=5000, ge=1, le=200_000)
    max_insights_per_run: int = Field(default=50, ge=1, le=500)
    incremental: bool = True
    include_event_payloads: bool = False
    excessive_model_invocations_threshold: int = Field(default=8, ge=2)
    repeated_tool_call_min_count: int = Field(default=2, ge=2)
    loop_cycle_min_count: int = Field(default=3, ge=2)
    retry_amplification_threshold: int = Field(default=3, ge=2)
    large_tool_result_chars_threshold: int = Field(default=50_000, ge=1)
    long_running_session_ms_threshold: float = Field(default=120_000.0, ge=1.0)
    multi_agent_hop_threshold: int = Field(default=4, ge=2)
    # Operator-supplied estimate rates only — never treated as AWS Pricing API evidence.
    estimated_input_token_usd: float | None = None
    estimated_output_token_usd: float | None = None


class LensCollectionFrequencies(BaseModel):
    """Minimum hours between successful scheduled collections per lens."""

    model_config = ConfigDict(extra="forbid")

    inventory: int = Field(default=24, ge=1, le=24 * 30)
    bedrock_finops: int = Field(default=24, ge=1, le=24 * 30)
    latency_analysis: int = Field(default=6, ge=1, le=24 * 14)
    prompt_analytics: int = Field(default=6, ge=1, le=24 * 14)
    rag_optimization: int = Field(default=24, ge=1, le=24 * 30)
    storage_optimization: int = Field(default=24, ge=1, le=24 * 30)
    agentops: int = Field(default=6, ge=1, le=24 * 14)


class OpsBudgetSettings(BaseModel):
    """Cross-lens request budgets enforced by the ops orchestrator."""

    model_config = ConfigDict(extra="forbid")

    athena_max_queries_per_run: int = Field(default=20, ge=1, le=200)
    cloudwatch_max_metric_queries_per_run: int = Field(default=120, ge=1, le=1000)
    cost_explorer_max_requests_per_run: int = Field(default=40, ge=1, le=500)


class OpsSettings(BaseModel):
    """Production deployment, locking, checkpoints, and report settings."""

    model_config = ConfigDict(extra="forbid")

    data_dir: Path = Path("./data")
    lock_path: Path = Path("./data/locks/ai-lens.lock")
    checkpoint_dir: Path = Path("./data/checkpoints")
    report_dir: Path = Path("./data/reports")
    staging_dir: Path = Path("./data/staging")
    published_dir: Path = Path("./data/published")
    lock_timeout_seconds: int = Field(default=3600, ge=30, le=24 * 3600)
    lock_stale_seconds: int = Field(default=7200, ge=60, le=48 * 3600)
    frequencies: LensCollectionFrequencies = Field(default_factory=LensCollectionFrequencies)
    budgets: OpsBudgetSettings = Field(default_factory=OpsBudgetSettings)
    daily_anomaly_report_hour_utc: int = Field(default=6, ge=0, le=23)
    weekly_optimization_weekday_utc: int = Field(default=0, ge=0, le=6)
    fail_open_on_partial: bool = True
    require_host_iam_credentials: bool = True
    # Cross-account isolation: warn/fail when AssumeRole targets omit ExternalId.
    require_external_id_on_assume_role: bool = False


class RecommendationEngineSettings(BaseModel):
    """Deterministic YAML-driven recommendation engine settings.

    Never claims guaranteed savings and never auto-applies remediations.
    Overlapping findings share savings budgets via exclusivity groups.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    ruleset_path: Path | None = None
    ruleset_version: str | None = None
    conservative_factor: float = Field(default=0.7, ge=0.1, le=1.0)
    default_environment: str = "unspecified"
    prevent_double_counting: bool = True
    auto_apply_remediations: bool = False
    claim_guaranteed_savings: bool = False

    @model_validator(mode="after")
    def enforce_safety_defaults(self) -> "RecommendationEngineSettings":
        if self.auto_apply_remediations:
            raise ValueError(
                "recommendation_engine.auto_apply_remediations must remain false; "
                "remediations are never applied automatically"
            )
        if self.claim_guaranteed_savings:
            raise ValueError(
                "recommendation_engine.claim_guaranteed_savings must remain false; "
                "savings are projected ranges only"
            )
        return self


class AppConfig(BaseModel):
    """Top-level application configuration."""

    model_config = ConfigDict(extra="forbid")

    app: AppSettings
    storage: StorageSettings
    aws: AwsSettings
    features: FeatureFlags = Field(default_factory=FeatureFlags)
    api: ApiSettings = Field(default_factory=ApiSettings)
    finops: FinOpsSettings = Field(default_factory=FinOpsSettings)
    latency: LatencySettings = Field(default_factory=LatencySettings)
    prompts: PromptAnalyticsSettings = Field(default_factory=PromptAnalyticsSettings)
    rag: RagSettings = Field(default_factory=RagSettings)
    storage_optimization: StorageOptimizationSettings = Field(
        default_factory=StorageOptimizationSettings
    )
    agentops: AgentOpsSettings = Field(default_factory=AgentOpsSettings)
    recommendation_engine: RecommendationEngineSettings = Field(
        default_factory=RecommendationEngineSettings
    )
    ops: OpsSettings = Field(default_factory=OpsSettings)

    @classmethod
    def validate_raw_config(cls, raw_config: dict[str, Any]) -> "AppConfig":
        """Validate a config mapping after enforcing repository-level security rules."""
        _assert_no_static_credentials(raw_config)
        return cls.model_validate(raw_config)


def _assert_no_static_credentials(value: Any, path: tuple[str, ...] = ()) -> None:
    """Reject any config tree containing static credential keys."""
    if isinstance(value, dict):
        for key, nested_value in value.items():
            normalized_key = key.lower()
            current_path = (*path, key)
            if normalized_key in FORBIDDEN_STATIC_CREDENTIAL_KEYS:
                joined_path = ".".join(current_path)
                msg = f"static AWS credentials are not allowed in config: {joined_path}"
                raise ValueError(msg)
            _assert_no_static_credentials(nested_value, current_path)
        return
    if isinstance(value, list):
        for index, nested_value in enumerate(value):
            _assert_no_static_credentials(nested_value, (*path, str(index)))
