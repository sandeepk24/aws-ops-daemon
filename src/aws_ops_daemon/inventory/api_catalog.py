"""Validated read-only AWS API catalog for inventory discovery.

Every operation used by discoverers must appear here and must exist in the
installed botocore service model. Mutating operations are rejected.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import botocore.session


_MUTATING_PREFIXES = (
    "Create",
    "Delete",
    "Update",
    "Put",
    "Tag",
    "Untag",
    "Start",
    "Stop",
    "Invoke",
    "Associate",
    "Disassociate",
    "Prepare",
    "Ingest",
    "Synchronize",
    "Submit",
    "Rotate",
    "Reset",
    "Set",
    "Add",
    "BatchCreate",
    "BatchDelete",
    "BatchUpdate",
    "BatchPut",
)


@dataclass(frozen=True)
class ApiOperation:
    """One approved read-only AWS API operation."""

    service: str
    operation: str
    iam_action: str
    description: str


# Explicit allowlist synchronized with discoverer call sites.
INVENTORY_API_OPERATIONS: tuple[ApiOperation, ...] = (
    ApiOperation("sts", "GetCallerIdentity", "sts:GetCallerIdentity", "Validate assumed role identity"),
    ApiOperation("sts", "AssumeRole", "sts:AssumeRole", "Assume configured inventory roles"),
    ApiOperation("bedrock", "ListFoundationModels", "bedrock:ListFoundationModels", "List foundation models"),
    ApiOperation("bedrock", "ListCustomModels", "bedrock:ListCustomModels", "List custom models"),
    ApiOperation("bedrock", "ListInferenceProfiles", "bedrock:ListInferenceProfiles", "List inference profiles"),
    ApiOperation("bedrock", "GetInferenceProfile", "bedrock:GetInferenceProfile", "Describe inference profile"),
    ApiOperation(
        "bedrock",
        "ListProvisionedModelThroughputs",
        "bedrock:ListProvisionedModelThroughputs",
        "List provisioned throughput",
    ),
    ApiOperation(
        "bedrock",
        "GetModelInvocationLoggingConfiguration",
        "bedrock:GetModelInvocationLoggingConfiguration",
        "Read model invocation logging config",
    ),
    ApiOperation("bedrock", "ListTagsForResource", "bedrock:ListTagsForResource", "Read Bedrock resource tags"),
    ApiOperation("bedrock-agent", "ListAgents", "bedrock:ListAgents", "List Bedrock agents"),
    ApiOperation("bedrock-agent", "GetAgent", "bedrock:GetAgent", "Describe Bedrock agent"),
    ApiOperation("bedrock-agent", "ListAgentAliases", "bedrock:ListAgentAliases", "List agent aliases"),
    ApiOperation("bedrock-agent", "ListAgentVersions", "bedrock:ListAgentVersions", "List agent versions"),
    ApiOperation(
        "bedrock-agent",
        "ListAgentKnowledgeBases",
        "bedrock:ListAgentKnowledgeBases",
        "List agent-attached knowledge bases",
    ),
    ApiOperation("bedrock-agent", "ListKnowledgeBases", "bedrock:ListKnowledgeBases", "List knowledge bases"),
    ApiOperation("bedrock-agent", "GetKnowledgeBase", "bedrock:GetKnowledgeBase", "Describe knowledge base"),
    ApiOperation("bedrock-agent", "ListDataSources", "bedrock:ListDataSources", "List KB data sources"),
    ApiOperation("bedrock-agent", "GetDataSource", "bedrock:GetDataSource", "Describe KB data source"),
    ApiOperation(
        "bedrock-agent",
        "ListTagsForResource",
        "bedrock:ListTagsForResource",
        "Read Bedrock Agent resource tags",
    ),
    ApiOperation(
        "bedrock-agentcore-control",
        "ListAgentRuntimes",
        "bedrock-agentcore:ListAgentRuntimes",
        "List AgentCore runtimes",
    ),
    ApiOperation(
        "bedrock-agentcore-control",
        "GetAgentRuntime",
        "bedrock-agentcore:GetAgentRuntime",
        "Describe AgentCore runtime",
    ),
    ApiOperation(
        "bedrock-agentcore-control",
        "ListGateways",
        "bedrock-agentcore:ListGateways",
        "List AgentCore gateways",
    ),
    ApiOperation(
        "bedrock-agentcore-control",
        "GetGateway",
        "bedrock-agentcore:GetGateway",
        "Describe AgentCore gateway",
    ),
    ApiOperation(
        "bedrock-agentcore-control",
        "ListMemories",
        "bedrock-agentcore:ListMemories",
        "List AgentCore memories",
    ),
    ApiOperation(
        "bedrock-agentcore-control",
        "GetMemory",
        "bedrock-agentcore:GetMemory",
        "Describe AgentCore memory",
    ),
    ApiOperation(
        "bedrock-agentcore-control",
        "ListTagsForResource",
        "bedrock-agentcore:ListTagsForResource",
        "Read AgentCore resource tags",
    ),
    ApiOperation(
        "opensearchserverless",
        "ListCollections",
        "aoss:ListCollections",
        "List OpenSearch Serverless collections",
    ),
    ApiOperation(
        "opensearchserverless",
        "BatchGetCollection",
        "aoss:BatchGetCollection",
        "Describe OpenSearch Serverless collections",
    ),
    ApiOperation(
        "opensearchserverless",
        "ListTagsForResource",
        "aoss:ListTagsForResource",
        "Read OpenSearch Serverless tags",
    ),
    ApiOperation("s3vectors", "ListVectorBuckets", "s3vectors:ListVectorBuckets", "List S3 Vectors buckets"),
    ApiOperation("s3", "GetBucketTagging", "s3:GetBucketTagging", "Read tags for associated S3 buckets"),
)


def _is_mutating_operation(operation_name: str) -> bool:
    return operation_name.startswith(_MUTATING_PREFIXES)


@lru_cache(maxsize=1)
def validate_inventory_api_catalog() -> tuple[ApiOperation, ...]:
    """Validate that every catalogued operation exists and is non-mutating."""
    session = botocore.session.get_session()
    validated: list[ApiOperation] = []
    errors: list[str] = []

    for entry in INVENTORY_API_OPERATIONS:
        if _is_mutating_operation(entry.operation):
            errors.append(f"{entry.service}.{entry.operation} looks mutating and is forbidden")
            continue
        try:
            model = session.get_service_model(entry.service)
        except Exception as exc:  # pragma: no cover - botocore service loader failures
            errors.append(f"service model unavailable for {entry.service}: {exc}")
            continue
        if entry.operation not in model.operation_names:
            errors.append(f"{entry.service}.{entry.operation} is not present in botocore")
            continue
        validated.append(entry)

    if errors:
        joined = "; ".join(errors)
        raise ValueError(f"inventory API catalog validation failed: {joined}")
    return tuple(validated)


def assert_operation_allowed(service: str, operation: str) -> ApiOperation:
    """Raise if a discoverer attempts an unapproved operation."""
    for entry in validate_inventory_api_catalog():
        if entry.service == service and entry.operation == operation:
            return entry
    msg = f"operation {service}.{operation} is not in the validated inventory allowlist"
    raise PermissionError(msg)
