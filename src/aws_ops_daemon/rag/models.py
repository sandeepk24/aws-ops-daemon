"""Typed models for Knowledge Base / RAG analytics."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.schemas.common import MissingDataState


class ChunkingStrategy(StrEnum):
    FIXED_SIZE = "FIXED_SIZE"
    NONE = "NONE"
    HIERARCHICAL = "HIERARCHICAL"
    SEMANTIC = "SEMANTIC"
    UNKNOWN = "UNKNOWN"


class IngestionJobStatus(StrEnum):
    STARTING = "STARTING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    UNKNOWN = "UNKNOWN"


class KnowledgeBaseProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    name: str | None = None
    account_id: str
    region: str
    status: str | None = None
    embedding_model_arn: str | None = None
    storage_type: str | None = None
    vector_store_identifier: str | None = None
    metadata_filtering_supported: bool | None = None
    parsing_strategy: str | None = None
    chunking_strategy: ChunkingStrategy = ChunkingStrategy.UNKNOWN
    chunk_max_tokens: int | None = None
    chunk_overlap_percentage: int | None = None
    hierarchical_levels: list[dict[str, Any]] = Field(default_factory=list)
    data_source_ids: list[str] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)


class DataSourceProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    data_source_id: str
    name: str | None = None
    status: str | None = None
    data_source_type: str | None = None
    parsing_strategy: str | None = None
    chunking_strategy: ChunkingStrategy = ChunkingStrategy.UNKNOWN
    chunk_max_tokens: int | None = None
    chunk_overlap_percentage: int | None = None
    metadata_configuration: dict[str, Any] = Field(default_factory=dict)
    s3_bucket_arn: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class IngestionJobRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    data_source_id: str
    ingestion_job_id: str
    status: IngestionJobStatus = IngestionJobStatus.UNKNOWN
    started_at: datetime | None = None
    updated_at: datetime | None = None
    duration_seconds: float | None = None
    documents_scanned: int | None = None
    documents_indexed: int | None = None
    documents_modified: int | None = None
    documents_deleted: int | None = None
    documents_failed: int | None = None
    failure_reasons: list[str] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)


class IngestionAnalytics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    data_source_id: str | None = None
    job_count: int = 0
    failed_job_count: int = 0
    repeated_failed_jobs: int = 0
    avg_duration_seconds: float | None = None
    p95_duration_seconds: float | None = None
    ingestion_frequency_per_day: float | None = None
    total_scanned: int = 0
    total_indexed: int = 0
    total_modified: int = 0
    total_deleted: int = 0
    total_failed: int = 0
    document_churn_rate: float | None = None
    repeated_modification_documents: int = 0
    parsing_strategy: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)


class EmbeddingCostEstimate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    embedding_model_arn: str | None = None
    embedding_model_id: str | None = None
    estimated_units: float | None = None
    unit_kind: str = "document_proxy"  # document_proxy | embedding_tokens
    estimated_usd: float | None = None
    status: MissingDataState = MissingDataState.MISSING
    notes: str | None = None


class RetrievalPassiveStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str | None = None
    application: str | None = None
    retrieval_requests: float | None = None
    empty_result_rate: float | None = None
    failure_rate: float | None = None
    avg_top_k: float | None = None
    avg_returned_chunks: float | None = None
    avg_returned_context_chars: float | None = None
    avg_rag_context_tokens: float | None = None
    duplicate_chunk_rate: float | None = None
    retrieval_latency_ms: float | None = None
    rerank_latency_ms: float | None = None
    rerank_estimated_usd: float | None = None
    rerank_cost_status: MissingDataState = MissingDataState.MISSING
    vector_utilization: float | None = None
    status: MissingDataState = MissingDataState.PARTIAL
    evidence: dict[str, Any] = Field(default_factory=dict)


class KnowledgeBaseCostAttribution(BaseModel):
    """Per-KB cost rollup when attribution evidence exists.

    USD fields remain MISSING unless verified Pricing/CUR rates support them.
    """

    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    embedding_model_id: str | None = None
    parsing_strategy: str | None = None
    chunking_strategy: str | None = None
    chunk_max_tokens: int | None = None
    chunk_overlap_percentage: int | None = None
    embedding_units: float | None = None
    embedding_estimated_usd: float | None = None
    embedding_cost_status: MissingDataState = MissingDataState.MISSING
    avg_rag_context_tokens: float | None = None
    retrieval_requests: float | None = None
    rag_context_estimated_usd: float | None = None
    rag_context_cost_status: MissingDataState = MissingDataState.MISSING
    associated_s3_bytes: float | None = None
    associated_vector_bytes: float | None = None
    associated_storage_estimated_usd: float | None = None
    associated_storage_cost_status: MissingDataState = MissingDataState.MISSING
    total_attributed_estimated_usd: float | None = None
    attribution_status: MissingDataState = MissingDataState.PARTIAL
    evidence: dict[str, Any] = Field(default_factory=dict)


class SpendDriverFinding(BaseModel):
    """Which Bedrock-adjacent factor appears to drive increased expenditure."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str
    driver: str  # large_retrieved_context | frequent_ingestion | expensive_embeddings | excessive_generation
    knowledge_base_id: str | None = None
    application: str | None = None
    contribution_share: float | None = None
    confidence: str = "medium"
    summary: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class InferenceCorrelationFinding(BaseModel):
    """Correlate KB retrieval characteristics with application inference spend."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str
    knowledge_base_id: str | None = None
    application: str | None = None
    method: str = "pearson_or_share"
    coefficient: float | None = None
    sample_size: int = 0
    avg_rag_context_tokens: float | None = None
    estimated_inference_usd: float | None = None
    interpretation: str
    status: MissingDataState = MissingDataState.MISSING
    evidence: dict[str, Any] = Field(default_factory=dict)


class EvaluationMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    knowledge_base_id: str
    top_k: int
    query_count: int
    recall_at_k: float | None = None
    mrr: float | None = None
    ndcg: float | None = None
    context_precision: float | None = None
    answer_correctness: float | None = None
    status: MissingDataState = MissingDataState.MISSING
    notes: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)


class RagRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendation_id: str
    category: str
    title: str
    summary: str
    severity: str
    confidence: str = "medium"
    projected_token_savings_low: int | None = None
    projected_token_savings_high: int | None = None
    projected_usd_savings_low: float | None = None
    projected_usd_savings_high: float | None = None
    savings_guaranteed: bool = False
    quality_risks: list[str] = Field(default_factory=list)
    implementation_steps: list[str] = Field(default_factory=list)
    migration_requirements: list[str] = Field(default_factory=list)
    validation_steps: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class RagCoverageReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_bases_discovered: int = 0
    data_sources_discovered: int = 0
    ingestion_jobs_observed: int = 0
    missing_chunking_config: int = 0
    missing_embedding_model: int = 0
    missing_passive_retrieval_telemetry: int = 0
    evaluation_skipped_reason: str | None = None
    notes: list[str] = Field(default_factory=list)


class RagAnalyticsSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    state: MissingDataState
    knowledge_bases: list[KnowledgeBaseProfile] = Field(default_factory=list)
    data_sources: list[DataSourceProfile] = Field(default_factory=list)
    ingestion_jobs: list[IngestionJobRecord] = Field(default_factory=list)
    ingestion_analytics: list[IngestionAnalytics] = Field(default_factory=list)
    embedding_costs: list[EmbeddingCostEstimate] = Field(default_factory=list)
    retrieval_stats: list[RetrievalPassiveStats] = Field(default_factory=list)
    kb_cost_attributions: list[KnowledgeBaseCostAttribution] = Field(default_factory=list)
    spend_drivers: list[SpendDriverFinding] = Field(default_factory=list)
    inference_correlations: list[InferenceCorrelationFinding] = Field(default_factory=list)
    evaluations: list[EvaluationMetrics] = Field(default_factory=list)
    recommendations: list[RagRecommendation] = Field(default_factory=list)
    coverage: RagCoverageReport = Field(default_factory=RagCoverageReport)
    metrics: dict[str, float] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)
    summary: str = ""
    errors: list[str] = Field(default_factory=list)
