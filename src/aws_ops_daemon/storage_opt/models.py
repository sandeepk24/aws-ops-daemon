"""Typed models for AI storage optimization analytics."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.schemas.common import MissingDataState


class AiStorageRole(StrEnum):
    KNOWLEDGE_BASE_SOURCE = "knowledge_base_source"
    INVOCATION_LOGS = "invocation_logs"
    AGENTCORE = "agentcore"
    RAG_APPLICATION = "rag_application"
    VECTOR_BACKEND = "vector_backend"
    UNKNOWN = "unknown"


class DuplicateConfidence(StrEnum):
    """How strongly available evidence suggests duplicate content."""

    CHECKSUM_MATCH = "checksum_match"
    STRONG_METADATA = "strong_metadata"
    ETAG_INCONCLUSIVE = "etag_inconclusive"
    UNKNOWN = "unknown"


class AiS3Resource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket_name: str
    prefix: str | None = None
    account_id: str
    region: str
    roles: list[AiStorageRole] = Field(default_factory=list)
    linked_knowledge_base_ids: list[str] = Field(default_factory=list)
    linked_data_source_ids: list[str] = Field(default_factory=list)
    linked_application_ids: list[str] = Field(default_factory=list)
    inventory_resource_id: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class S3BucketAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket_name: str
    account_id: str
    region: str
    roles: list[AiStorageRole] = Field(default_factory=list)
    object_count: float | None = None
    total_bytes: float | None = None
    storage_class_bytes: dict[str, float] = Field(default_factory=dict)
    versioning_status: str | None = None
    noncurrent_version_bytes: float | None = None
    lifecycle_rules_present: bool | None = None
    lifecycle_rule_count: int | None = None
    incomplete_multipart_uploads: int | None = None
    inventory_configured: bool | None = None
    storage_lens_covered: bool | None = None
    request_count: float | None = None
    bytes_downloaded: float | None = None
    access_activity_status: MissingDataState = MissingDataState.MISSING
    size_source: str | None = None
    notes: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class DuplicateCandidateGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    confidence: DuplicateConfidence
    object_count: int
    total_bytes: float | None = None
    checksum_algorithm: str | None = None
    checksum_value: str | None = None
    etag: str | None = None
    sample_keys: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class VectorBackendKind(StrEnum):
    OPENSEARCH_SERVERLESS = "opensearch_serverless"
    OPENSEARCH_MANAGED = "opensearch_managed"
    AURORA_POSTGRESQL = "aurora_postgresql"
    S3_VECTORS = "s3_vectors"
    OTHER = "other"


class VectorBackendProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backend_id: str
    kind: VectorBackendKind
    name: str | None = None
    account_id: str
    region: str
    arn: str | None = None
    linked_knowledge_base_ids: list[str] = Field(default_factory=list)
    storage_bytes: float | None = None
    capacity_units: float | None = None
    utilization: float | None = None
    compute_metric: float | None = None
    request_count: float | None = None
    status: MissingDataState = MissingDataState.PARTIAL
    notes: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class OverlapFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str
    knowledge_base_ids: list[str] = Field(default_factory=list)
    shared_bucket: str | None = None
    shared_prefixes: list[str] = Field(default_factory=list)
    shared_vector_backend_id: str | None = None
    confidence: str = "inferred"
    summary: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class DependencyCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_key: str
    has_active_dependencies: bool | None = None
    dependency_count: int = 0
    dependency_kinds: list[str] = Field(default_factory=list)
    validated: bool = False
    notes: list[str] = Field(default_factory=list)


class StorageRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendation_id: str
    category: str
    title: str
    summary: str
    severity: str
    confidence: str = "medium"
    projected_usd_savings_low: float | None = None
    projected_usd_savings_high: float | None = None
    projected_gb_savings_low: float | None = None
    projected_gb_savings_high: float | None = None
    savings_guaranteed: bool = False
    quality_risks: list[str] = Field(default_factory=list)
    implementation_steps: list[str] = Field(default_factory=list)
    migration_requirements: list[str] = Field(default_factory=list)
    validation_steps: list[str] = Field(default_factory=list)
    dependency_checks: list[DependencyCheck] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class KnowledgeBaseStorageAttribution(BaseModel):
    """S3 + vector storage associated with a Knowledge Base (bytes; USD when verified)."""

    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    associated_s3_bytes: float | None = None
    associated_vector_bytes: float | None = None
    associated_s3_buckets: list[str] = Field(default_factory=list)
    vector_backend_ids: list[str] = Field(default_factory=list)
    estimated_storage_usd: float | None = None
    cost_status: MissingDataState = MissingDataState.MISSING
    notes: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)


class StorageCoverageReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ai_s3_resources: int = 0
    buckets_analyzed: int = 0
    vector_backends: int = 0
    missing_inventory_reports: int = 0
    missing_access_activity: int = 0
    full_scans_skipped: int = 0
    source_document_downloads: int = 0
    notes: list[str] = Field(default_factory=list)


class StorageOptimizationSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    state: MissingDataState
    ai_s3_resources: list[AiS3Resource] = Field(default_factory=list)
    bucket_analyses: list[S3BucketAnalysis] = Field(default_factory=list)
    duplicate_groups: list[DuplicateCandidateGroup] = Field(default_factory=list)
    vector_backends: list[VectorBackendProfile] = Field(default_factory=list)
    overlaps: list[OverlapFinding] = Field(default_factory=list)
    kb_storage_attributions: list[KnowledgeBaseStorageAttribution] = Field(default_factory=list)
    recommendations: list[StorageRecommendation] = Field(default_factory=list)
    coverage: StorageCoverageReport = Field(default_factory=StorageCoverageReport)
    metrics: dict[str, float] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)
    summary: str = ""
    errors: list[str] = Field(default_factory=list)
