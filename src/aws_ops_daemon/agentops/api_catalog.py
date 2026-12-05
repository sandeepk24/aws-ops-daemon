"""Validated read-only AWS APIs for AgentOps analytics."""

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
    "Cancel",
    "Invoke",
    "Save",
)


@dataclass(frozen=True)
class ApiOperation:
    service: str
    operation: str
    iam_action: str
    description: str
    optional: bool = False


AGENTOPS_API_OPERATIONS: tuple[ApiOperation, ...] = (
    ApiOperation("sts", "AssumeRole", "sts:AssumeRole", "Assume AgentOps roles"),
    ApiOperation("sts", "GetCallerIdentity", "sts:GetCallerIdentity", "Validate caller identity"),
    # AgentCore observability / control reads (optional: soft-skip on older botocore)
    ApiOperation(
        "bedrock-agentcore-control",
        "ListAgentInsightStores",
        "bedrock-agentcore:ListAgentInsightStores",
        "List AgentCore insight stores",
        True,
    ),
    ApiOperation(
        "bedrock-agentcore-control",
        "GetAgentInsightStore",
        "bedrock-agentcore:GetAgentInsightStore",
        "Describe AgentCore insight store",
        True,
    ),
    ApiOperation(
        "bedrock-agentcore-control",
        "ListAgentRuntimes",
        "bedrock-agentcore:ListAgentRuntimes",
        "List AgentCore runtimes for attribution",
        True,
    ),
    ApiOperation(
        "bedrock-agentcore",
        "ListAgentInsights",
        "bedrock-agentcore:ListAgentInsights",
        "List AgentCore observability insights",
        True,
    ),
    ApiOperation(
        "bedrock-agentcore",
        "GetAgentInsight",
        "bedrock-agentcore:GetAgentInsight",
        "Read AgentCore insight details",
        True,
    ),
    # Traces
    ApiOperation("xray", "GetTraceSummaries", "xray:GetTraceSummaries", "List agent execution traces"),
    ApiOperation("xray", "BatchGetTraces", "xray:BatchGetTraces", "Fetch trace segments for graph rebuild"),
    ApiOperation("xray", "GetTraceGraph", "xray:GetTraceGraph", "Optional service graph context"),
    # Application logs (OTel / agent runtime logs)
    ApiOperation("logs", "DescribeLogGroups", "logs:DescribeLogGroups", "Validate agent log groups"),
    ApiOperation("logs", "FilterLogEvents", "logs:FilterLogEvents", "Collect application/OTel agent logs"),
    # Metrics
    ApiOperation("cloudwatch", "ListMetrics", "cloudwatch:ListMetrics", "Discover AgentCore metrics"),
    ApiOperation("cloudwatch", "GetMetricData", "cloudwatch:GetMetricData", "Collect AgentCore metric series"),
)


@lru_cache(maxsize=1)
def validate_agentops_api_catalog() -> tuple[ApiOperation, ...]:
    from aws_ops_daemon.aws.catalog_validate import validate_botocore_operations

    validated, errors = validate_botocore_operations(
        AGENTOPS_API_OPERATIONS,
        catalog_name="agentops",
        session_factory=botocore.session.get_session,
        is_mutating=lambda op: op.startswith(_MUTATING_PREFIXES),
    )
    if errors:
        raise ValueError("agentops API catalog validation failed: " + "; ".join(errors))
    return tuple(validated)  # type: ignore[return-value]


def assert_agentops_operation_allowed(service: str, operation: str) -> ApiOperation:
    for entry in validate_agentops_api_catalog():
        if entry.service == service and entry.operation == operation:
            return entry
    raise PermissionError(f"operation {service}.{operation} is not in the AgentOps allowlist")
