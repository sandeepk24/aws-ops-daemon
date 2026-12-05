from pathlib import Path

import pytest

from aws_ops_daemon.config.models import StorageOptimizationSettings
from aws_ops_daemon.inventory.models import InventoryResource, ResourceKind
from aws_ops_daemon.storage_opt.api_catalog import (
    assert_source_document_download_authorized,
    assert_storage_opt_operation_allowed,
    validate_storage_opt_api_catalog,
)
from aws_ops_daemon.storage_opt.association import (
    associate_ai_storage_resources,
    find_overlapping_knowledge_base_datasets,
)
from aws_ops_daemon.storage_opt.iam_policy import generate_storage_opt_least_privilege_policy
from aws_ops_daemon.storage_opt.models import AiStorageRole


def test_storage_opt_catalog_is_read_only() -> None:
    catalog = validate_storage_opt_api_catalog()
    ops = {(entry.service, entry.operation) for entry in catalog}
    assert ("s3", "ListBucketInventoryConfigurations") in ops
    assert ("s3control", "ListStorageLensConfigurations") in ops
    assert ("s3", "DeleteObject") not in ops
    assert_storage_opt_operation_allowed("s3", "GetBucketLifecycleConfiguration")


def test_source_document_download_gated() -> None:
    with pytest.raises(PermissionError):
        assert_source_document_download_authorized(allow=False)


def test_policy_denies_mutations() -> None:
    policy = generate_storage_opt_least_privilege_policy()
    deny_actions = {
        action
        for stmt in policy["Statement"]
        if stmt.get("Effect") == "Deny"
        for action in stmt.get("Action", [])
    }
    assert "s3:DeleteObject" in deny_actions
    assert Path("policies/aws-ops-daemon-storage-opt-readonly.json").exists()


def test_associate_kb_and_log_buckets() -> None:
    resources = [
        InventoryResource(
            resource_id="s3_bucket:111:us-east-1:kb-docs",
            kind=ResourceKind.S3_BUCKET,
            name="kb-docs",
            account_id="111122223333",
            account_name="acct",
            region="us-east-1",
            service="s3",
            attributes={"linked_knowledge_base_id": "kb1", "linked_data_source_id": "ds1"},
        ),
        InventoryResource(
            resource_id="s3_prefix:111:us-east-1:kb-docs/shared/",
            kind=ResourceKind.S3_PREFIX,
            name="shared/",
            account_id="111122223333",
            account_name="acct",
            region="us-east-1",
            service="s3",
            attributes={
                "bucket_name": "kb-docs",
                "prefix": "shared/",
                "linked_knowledge_base_id": "kb2",
            },
        ),
        InventoryResource(
            resource_id="vector:111:us-east-1:col-1",
            kind=ResourceKind.OPENSEARCH_SERVERLESS_COLLECTION,
            name="col-1",
            account_id="111122223333",
            account_name="acct",
            region="us-east-1",
            service="opensearchserverless",
            attributes={"storage_type": "OPENSEARCH_SERVERLESS", "linked_knowledge_base_id": "kb1"},
        ),
    ]
    s3, vectors = associate_ai_storage_resources(
        resources,
        StorageOptimizationSettings(),
        invocation_log_buckets=[("inv-logs", "bedrock/", "111122223333", "us-east-1")],
    )
    roles = {item.bucket_name: set(item.roles) for item in s3}
    assert AiStorageRole.KNOWLEDGE_BASE_SOURCE in roles["kb-docs"]
    assert AiStorageRole.INVOCATION_LOGS in roles["inv-logs"]
    assert len(vectors) == 1
    overlaps = find_overlapping_knowledge_base_datasets(s3, vectors)
    assert any(item.get("shared_bucket") == "kb-docs" for item in overlaps)
