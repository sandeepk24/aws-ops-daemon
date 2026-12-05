"""Validated read-only AWS APIs for AI storage optimization."""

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
    "Abort",
    "Complete",
    "Copy",
    "Upload",
    "Write",
    "Restore",
)


@dataclass(frozen=True)
class ApiOperation:
    service: str
    operation: str
    iam_action: str
    description: str


STORAGE_OPT_API_OPERATIONS: tuple[ApiOperation, ...] = (
    ApiOperation("sts", "AssumeRole", "sts:AssumeRole", "Assume storage optimization roles"),
    ApiOperation("sts", "GetCallerIdentity", "sts:GetCallerIdentity", "Validate caller identity"),
    # Associate AI S3 / vector resources
    ApiOperation("bedrock-agent", "ListKnowledgeBases", "bedrock:ListKnowledgeBases", "List knowledge bases"),
    ApiOperation("bedrock-agent", "GetKnowledgeBase", "bedrock:GetKnowledgeBase", "Describe knowledge base storage"),
    ApiOperation("bedrock-agent", "ListDataSources", "bedrock:ListDataSources", "List KB data sources"),
    ApiOperation("bedrock-agent", "GetDataSource", "bedrock:GetDataSource", "Describe S3 data-source linkage"),
    ApiOperation(
        "bedrock",
        "GetModelInvocationLoggingConfiguration",
        "bedrock:GetModelInvocationLoggingConfiguration",
        "Discover invocation-log S3 destinations",
    ),
    # S3 metadata / inventory / multipart (no deletes, no Put*)
    ApiOperation("s3", "ListBuckets", "s3:ListAllMyBuckets", "List account buckets when needed"),
    ApiOperation("s3", "GetBucketLocation", "s3:GetBucketLocation", "Resolve bucket region"),
    ApiOperation("s3", "GetBucketTagging", "s3:GetBucketTagging", "Read bucket tags"),
    ApiOperation("s3", "GetBucketVersioning", "s3:GetBucketVersioning", "Read versioning status"),
    ApiOperation(
        "s3",
        "GetBucketLifecycleConfiguration",
        "s3:GetLifecycleConfiguration",
        "Read lifecycle policies",
    ),
    ApiOperation(
        "s3",
        "ListBucketInventoryConfigurations",
        "s3:GetInventoryConfiguration",
        "Discover S3 Inventory configurations",
    ),
    ApiOperation(
        "s3",
        "GetBucketInventoryConfiguration",
        "s3:GetInventoryConfiguration",
        "Read S3 Inventory configuration details",
    ),
    ApiOperation("s3", "ListMultipartUploads", "s3:ListMultipartUploadParts", "List incomplete multipart uploads"),
    ApiOperation("s3", "ListObjectsV2", "s3:ListBucket", "Optional bounded object sample (disabled by default)"),
    ApiOperation("s3", "ListObjectVersions", "s3:ListBucketVersions", "Optional version metadata sample"),
    ApiOperation("s3", "GetObjectAttributes", "s3:GetObjectAttributes", "Read checksums without downloading body"),
    ApiOperation("s3", "HeadObject", "s3:GetObject", "Read object metadata without body download"),
    ApiOperation("s3", "GetObject", "s3:GetObject", "Download inventory reports only when authorized"),
    ApiOperation("s3", "GetObjectTagging", "s3:GetObjectTagging", "Read object tags for duplicate metadata"),
    # Storage Lens
    ApiOperation(
        "s3control",
        "ListStorageLensConfigurations",
        "s3:ListStorageLensConfigurations",
        "Discover Storage Lens configurations",
    ),
    ApiOperation(
        "s3control",
        "GetStorageLensConfiguration",
        "s3:GetStorageLensConfiguration",
        "Read Storage Lens configuration",
    ),
    # Vector backends
    ApiOperation("opensearchserverless", "ListCollections", "aoss:ListCollections", "List AOSS collections"),
    ApiOperation(
        "opensearchserverless",
        "BatchGetCollection",
        "aoss:BatchGetCollection",
        "Describe AOSS collections",
    ),
    ApiOperation(
        "opensearchserverless",
        "ListLifecyclePolicies",
        "aoss:ListLifecyclePolicies",
        "Read AOSS lifecycle policies",
    ),
    ApiOperation("opensearch", "ListDomainNames", "es:ListDomainNames", "List OpenSearch managed domains"),
    ApiOperation("opensearch", "DescribeDomain", "es:DescribeDomain", "Describe OpenSearch domain capacity"),
    ApiOperation("opensearch", "DescribeDomains", "es:DescribeDomain", "Batch describe OpenSearch domains"),
    ApiOperation("rds", "DescribeDBClusters", "rds:DescribeDBClusters", "Describe Aurora clusters for pgvector"),
    ApiOperation("rds", "DescribeDBInstances", "rds:DescribeDBInstances", "Describe RDS instances"),
    ApiOperation("s3vectors", "ListVectorBuckets", "s3vectors:ListVectorBuckets", "List S3 Vectors buckets"),
    # Metrics
    ApiOperation("cloudwatch", "ListMetrics", "cloudwatch:ListMetrics", "Discover storage/vector metrics"),
    ApiOperation("cloudwatch", "GetMetricData", "cloudwatch:GetMetricData", "Collect utilization metrics"),
)


@lru_cache(maxsize=1)
def validate_storage_opt_api_catalog() -> tuple[ApiOperation, ...]:
    session = botocore.session.get_session()
    validated: list[ApiOperation] = []
    errors: list[str] = []
    for entry in STORAGE_OPT_API_OPERATIONS:
        if entry.operation.startswith(_MUTATING_PREFIXES):
            errors.append(f"{entry.service}.{entry.operation} looks mutating")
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
        raise ValueError("storage optimization API catalog validation failed: " + "; ".join(errors))
    return tuple(validated)


def assert_storage_opt_operation_allowed(service: str, operation: str) -> ApiOperation:
    for entry in validate_storage_opt_api_catalog():
        if entry.service == service and entry.operation == operation:
            return entry
    raise PermissionError(f"operation {service}.{operation} is not in the storage optimization allowlist")


def assert_source_document_download_authorized(*, allow: bool) -> None:
    if not allow:
        raise PermissionError(
            "source document download is disabled; set "
            "storage_optimization.allow_download_source_documents=true only when explicitly authorized"
        )
