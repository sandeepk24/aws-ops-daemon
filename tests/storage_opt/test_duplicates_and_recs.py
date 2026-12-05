from aws_ops_daemon.config.models import StorageOptimizationSettings
from aws_ops_daemon.storage_opt.dependencies import validate_storage_dependencies
from aws_ops_daemon.storage_opt.duplicates import detect_duplicate_groups
from aws_ops_daemon.storage_opt.models import (
    AiS3Resource,
    AiStorageRole,
    DuplicateConfidence,
    OverlapFinding,
    S3BucketAnalysis,
    VectorBackendKind,
    VectorBackendProfile,
)
from aws_ops_daemon.storage_opt.recommendations import generate_storage_recommendations
from aws_ops_daemon.schemas.common import MissingDataState
from aws_ops_daemon.inventory.models import (
    DependencyEdge,
    InventoryResource,
    RelationshipConfidence,
    RelationshipType,
    ResourceKind,
)


def test_etag_only_duplicates_are_inconclusive() -> None:
    rows = [
        {"key": "a.pdf", "size": 10, "etag": "abc", "storage_class": "STANDARD"},
        {"key": "b.pdf", "size": 11, "etag": "abc", "storage_class": "STANDARD"},
    ]
    groups = detect_duplicate_groups(rows, StorageOptimizationSettings())
    assert groups
    assert all(g.confidence == DuplicateConfidence.ETAG_INCONCLUSIVE for g in groups)
    assert any("do not prove identical content" in note.lower() for g in groups for note in g.notes)


def test_checksum_duplicates_are_strong() -> None:
    rows = [
        {
            "key": "a.pdf",
            "size": 10,
            "checksum": "deadbeef",
            "checksum_algorithm": "SHA256",
            "storage_class": "STANDARD",
        },
        {
            "key": "copies/a.pdf",
            "size": 10,
            "checksum": "deadbeef",
            "checksum_algorithm": "SHA256",
            "storage_class": "STANDARD",
        },
    ]
    groups = detect_duplicate_groups(rows, StorageOptimizationSettings())
    assert any(g.confidence == DuplicateConfidence.CHECKSUM_MATCH for g in groups)


def test_recommendations_require_dependency_validation_and_reject_lastmodified_only() -> None:
    settings = StorageOptimizationSettings(incomplete_multipart_count_threshold=1)
    analyses = [
        S3BucketAnalysis(
            bucket_name="kb-docs",
            account_id="111122223333",
            region="us-east-1",
            roles=[AiStorageRole.KNOWLEDGE_BASE_SOURCE],
            lifecycle_rules_present=False,
            incomplete_multipart_uploads=5,
            noncurrent_version_bytes=6_000_000_000,
            access_activity_status=MissingDataState.AVAILABLE,
            request_count=0.0,
        )
    ]
    s3 = [
        AiS3Resource(
            bucket_name="kb-docs",
            account_id="111122223333",
            region="us-east-1",
            roles=[AiStorageRole.KNOWLEDGE_BASE_SOURCE],
            linked_knowledge_base_ids=["kb1"],
            inventory_resource_id="s3_bucket:111:us-east-1:kb-docs",
        )
    ]
    inventory = [
        InventoryResource(
            resource_id="s3_bucket:111:us-east-1:kb-docs",
            kind=ResourceKind.S3_BUCKET,
            name="kb-docs",
            account_id="111122223333",
            account_name="acct",
            region="us-east-1",
            service="s3",
        ),
        InventoryResource(
            resource_id="knowledge_base:111:us-east-1:kb1",
            kind=ResourceKind.KNOWLEDGE_BASE,
            name="kb1",
            account_id="111122223333",
            account_name="acct",
            region="us-east-1",
            service="bedrock-agent",
        ),
    ]
    edges = [
        DependencyEdge(
            edge_id="e1",
            source_resource_id="knowledge_base:111:us-east-1:kb1",
            target_resource_id="s3_bucket:111:us-east-1:kb-docs",
            relationship_type=RelationshipType.READS_FROM_S3,
            confidence=RelationshipConfidence.CONFIRMED,
            evidence="test",
        )
    ]
    checks = validate_storage_dependencies(
        s3_resources=s3,
        vector_backends=[],
        inventory_resources=inventory,
        edges=edges,
    )
    assert checks["kb-docs"].has_active_dependencies is True

    recs = generate_storage_recommendations(
        bucket_analyses=analyses,
        duplicate_groups=detect_duplicate_groups(
            [
                {"key": "a", "etag": "x", "size": 1},
                {"key": "b", "etag": "x", "size": 2},
            ],
            settings,
        ),
        vector_backends=[
            VectorBackendProfile(
                backend_id="vector:1",
                kind=VectorBackendKind.OPENSEARCH_SERVERLESS,
                account_id="111122223333",
                region="us-east-1",
                utilization=0.05,
                linked_knowledge_base_ids=["kb1"],
            )
        ],
        overlaps=[
            OverlapFinding(
                finding_id="o1",
                knowledge_base_ids=["kb1", "kb2"],
                shared_bucket="kb-docs",
                summary="shared",
            )
        ],
        dependency_checks=checks,
        settings=settings,
    )
    assert recs
    assert any(r.category == "deduplication" for r in recs)
    assert any("LastModified" in " ".join(r.quality_risks) for r in recs)
    assert any(r.dependency_checks for r in recs)
