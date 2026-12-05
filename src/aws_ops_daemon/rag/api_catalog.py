"""Validated read-only AWS APIs for Knowledge Base / RAG analytics."""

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
    "Associate",
    "Disassociate",
    "Ingest",
)

# Retrieve is allowed only for explicitly authorized evaluation runs.
# RetrieveAndGenerate is intentionally excluded from this allowlist.
_ALLOWED_RUNTIME_RETRIEVE = {("bedrock-agent-runtime", "Retrieve")}


@dataclass(frozen=True)
class ApiOperation:
    service: str
    operation: str
    iam_action: str
    description: str


RAG_API_OPERATIONS: tuple[ApiOperation, ...] = (
    ApiOperation("sts", "AssumeRole", "sts:AssumeRole", "Assume RAG analytics roles"),
    ApiOperation("sts", "GetCallerIdentity", "sts:GetCallerIdentity", "Validate caller identity"),
    ApiOperation("bedrock-agent", "ListKnowledgeBases", "bedrock:ListKnowledgeBases", "List knowledge bases"),
    ApiOperation("bedrock-agent", "GetKnowledgeBase", "bedrock:GetKnowledgeBase", "Describe knowledge base"),
    ApiOperation("bedrock-agent", "ListDataSources", "bedrock:ListDataSources", "List data sources"),
    ApiOperation("bedrock-agent", "GetDataSource", "bedrock:GetDataSource", "Describe data source / chunking"),
    ApiOperation("bedrock-agent", "ListIngestionJobs", "bedrock:ListIngestionJobs", "List ingestion jobs"),
    ApiOperation("bedrock-agent", "GetIngestionJob", "bedrock:GetIngestionJob", "Describe ingestion job stats"),
    ApiOperation(
        "bedrock-agent",
        "ListKnowledgeBaseDocuments",
        "bedrock:ListKnowledgeBaseDocuments",
        "List indexed documents (read-only)",
    ),
    ApiOperation(
        "bedrock-agent",
        "GetKnowledgeBaseDocuments",
        "bedrock:GetKnowledgeBaseDocuments",
        "Read document indexing metadata",
    ),
    ApiOperation(
        "bedrock-agent",
        "ListTagsForResource",
        "bedrock:ListTagsForResource",
        "Read KB resource tags",
    ),
    ApiOperation("cloudwatch", "ListMetrics", "cloudwatch:ListMetrics", "Discover KB metrics"),
    ApiOperation("cloudwatch", "GetMetricData", "cloudwatch:GetMetricData", "Collect KB metric timeseries"),
    ApiOperation("logs", "FilterLogEvents", "logs:FilterLogEvents", "Passive retrieval log analysis"),
    ApiOperation("logs", "DescribeLogGroups", "logs:DescribeLogGroups", "Validate log groups"),
    ApiOperation("xray", "GetTraceSummaries", "xray:GetTraceSummaries", "Optional retrieval span summaries"),
    ApiOperation("xray", "BatchGetTraces", "xray:BatchGetTraces", "Optional retrieval span details"),
    ApiOperation(
        "opensearchserverless",
        "ListCollections",
        "aoss:ListCollections",
        "Observe OpenSearch Serverless collections for utilization context",
    ),
    ApiOperation(
        "opensearchserverless",
        "BatchGetCollection",
        "aoss:BatchGetCollection",
        "Describe OpenSearch Serverless collections",
    ),
    # Authorized evaluation only — never RetrieveAndGenerate.
    ApiOperation(
        "bedrock-agent-runtime",
        "Retrieve",
        "bedrock:Retrieve",
        "Authorized evaluation retrieval only (never auto-ingest / RAG)",
    ),
)


@lru_cache(maxsize=1)
def validate_rag_api_catalog() -> tuple[ApiOperation, ...]:
    session = botocore.session.get_session()
    validated: list[ApiOperation] = []
    errors: list[str] = []
    for entry in RAG_API_OPERATIONS:
        if entry.operation.startswith(_MUTATING_PREFIXES):
            errors.append(f"{entry.service}.{entry.operation} looks mutating")
            continue
        if entry.service == "bedrock-agent-runtime" and entry.operation != "Retrieve":
            errors.append(f"{entry.service}.{entry.operation} is not allowed for RAG analytics")
            continue
        try:
            model = session.get_service_model(entry.service)
        except Exception as exc:  # pragma: no cover
            errors.append(f"{entry.service}: {exc}")
            continue
        if entry.operation not in model.operation_names:
            errors.append(f"{entry.service}.{entry.operation} missing from botocore")
            continue
        validated.append(entry)
    if errors:
        raise ValueError("rag API catalog validation failed: " + "; ".join(errors))
    return tuple(validated)


def assert_rag_operation_allowed(service: str, operation: str) -> ApiOperation:
    for entry in validate_rag_api_catalog():
        if entry.service == service and entry.operation == operation:
            if (service, operation) in _ALLOWED_RUNTIME_RETRIEVE:
                return entry
            if service == "bedrock-agent-runtime":
                raise PermissionError("runtime retrieval requires authorized evaluation path")
            return entry
    raise PermissionError(f"operation {service}.{operation} is not in the RAG allowlist")


def assert_retrieve_authorized(*, allow_retrieve: bool) -> None:
    if not allow_retrieve:
        raise PermissionError(
            "bedrock-agent-runtime.Retrieve is disabled; enable rag.evaluation.allow_retrieve "
            "with an approved dataset and budget"
        )
    assert_rag_operation_allowed("bedrock-agent-runtime", "Retrieve")
