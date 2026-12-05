"""Typed inventory resource, relationship, and snapshot schemas."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.schemas.common import MissingDataState


class ResourceKind(StrEnum):
    """Canonical inventory resource kinds discovered by aws-ops-daemon."""

    FOUNDATION_MODEL = "foundation_model"
    CUSTOM_MODEL = "custom_model"
    INFERENCE_PROFILE = "inference_profile"
    PROVISIONED_THROUGHPUT = "provisioned_throughput"
    BEDROCK_AGENT = "bedrock_agent"
    BEDROCK_AGENT_ALIAS = "bedrock_agent_alias"
    BEDROCK_AGENT_VERSION = "bedrock_agent_version"
    AGENTCORE_RUNTIME = "agentcore_runtime"
    AGENTCORE_GATEWAY = "agentcore_gateway"
    AGENTCORE_MEMORY = "agentcore_memory"
    KNOWLEDGE_BASE = "knowledge_base"
    DATA_SOURCE = "data_source"
    OPENSEARCH_SERVERLESS_COLLECTION = "opensearch_serverless_collection"
    VECTOR_STORE = "vector_store"
    S3_BUCKET = "s3_bucket"
    S3_PREFIX = "s3_prefix"
    MODEL_INVOCATION_LOGGING = "model_invocation_logging"
    APPLICATION = "application"


class RelationshipConfidence(StrEnum):
    """Whether a graph edge was confirmed from APIs or inferred heuristically."""

    CONFIRMED = "confirmed"
    INFERRED = "inferred"


class RelationshipType(StrEnum):
    """Semantic relationship between inventory nodes."""

    USES_MODEL = "uses_model"
    USES_INFERENCE_PROFILE = "uses_inference_profile"
    HAS_ALIAS = "has_alias"
    HAS_VERSION = "has_version"
    ATTACHED_KNOWLEDGE_BASE = "attached_knowledge_base"
    HAS_DATA_SOURCE = "has_data_source"
    STORES_IN_VECTOR_STORE = "stores_in_vector_store"
    READS_FROM_S3 = "reads_from_s3"
    LOGS_TO_S3 = "logs_to_s3"
    LOGS_TO_CLOUDWATCH = "logs_to_cloudwatch"
    USES_EMBEDDING_MODEL = "uses_embedding_model"
    PROVISIONS_MODEL = "provisions_model"
    PROFILE_INCLUDES_MODEL = "profile_includes_model"
    OWNED_BY_APPLICATION = "owned_by_application"
    USES_AGENTCORE_RUNTIME = "uses_agentcore_runtime"
    USES_AGENTCORE_GATEWAY = "uses_agentcore_gateway"
    USES_AGENTCORE_MEMORY = "uses_agentcore_memory"


class RegionalAvailability(StrEnum):
    """Regional service availability observed during discovery."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    ACCESS_DENIED = "access_denied"
    UNKNOWN = "unknown"


class InventoryError(BaseModel):
    """Partial-failure detail for a discoverer or target."""

    model_config = ConfigDict(extra="forbid")

    scope: str
    operation: str | None = None
    error_type: str
    message: str
    retryable: bool = False


class InventoryResource(BaseModel):
    """Normalized inventory resource record."""

    model_config = ConfigDict(extra="forbid")

    resource_id: str
    kind: ResourceKind
    arn: str | None = None
    name: str | None = None
    account_id: str
    account_name: str
    region: str
    service: str
    status: str | None = None
    tags: dict[str, str] = Field(default_factory=dict)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    attributes: dict[str, Any] = Field(default_factory=dict)
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DependencyEdge(BaseModel):
    """Directed dependency between two inventory resources."""

    model_config = ConfigDict(extra="forbid")

    edge_id: str
    source_resource_id: str
    target_resource_id: str
    relationship_type: RelationshipType
    confidence: RelationshipConfidence
    evidence: str
    attributes: dict[str, Any] = Field(default_factory=dict)


class TargetDiscoveryResult(BaseModel):
    """Discovery outcome for one account/region target."""

    model_config = ConfigDict(extra="forbid")

    account_id: str
    account_name: str
    region: str
    state: MissingDataState
    regional_availability: dict[str, RegionalAvailability] = Field(default_factory=dict)
    resources: list[InventoryResource] = Field(default_factory=list)
    errors: list[InventoryError] = Field(default_factory=list)
    started_at: datetime
    finished_at: datetime


class InventorySnapshot(BaseModel):
    """Timestamped multi-account inventory snapshot including dependency graph."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    state: MissingDataState
    read_only: bool = True
    targets: list[TargetDiscoveryResult] = Field(default_factory=list)
    resources: list[InventoryResource] = Field(default_factory=list)
    edges: list[DependencyEdge] = Field(default_factory=list)
    errors: list[InventoryError] = Field(default_factory=list)
    summary: dict[str, int] = Field(default_factory=dict)
