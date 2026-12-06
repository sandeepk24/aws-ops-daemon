"""Lifecycle, deduplication, retention, consolidation, and right-sizing recommendations."""

from __future__ import annotations

from aws_ops_daemon.config.models import StorageOptimizationSettings
from aws_ops_daemon.storage_opt.models import (
    DependencyCheck,
    DuplicateCandidateGroup,
    DuplicateConfidence,
    OverlapFinding,
    S3BucketAnalysis,
    StorageRecommendation,
    VectorBackendProfile,
)
from aws_ops_daemon.schemas.common import MissingDataState


def generate_storage_recommendations(
    *,
    bucket_analyses: list[S3BucketAnalysis],
    duplicate_groups: list[DuplicateCandidateGroup],
    vector_backends: list[VectorBackendProfile],
    overlaps: list[OverlapFinding],
    dependency_checks: dict[str, DependencyCheck],
    settings: StorageOptimizationSettings,
) -> list[StorageRecommendation]:
    recs: list[StorageRecommendation] = []
    recs.extend(_lifecycle_recs(bucket_analyses, dependency_checks, settings))
    recs.extend(_multipart_recs(bucket_analyses, settings))
    recs.extend(_dedup_recs(duplicate_groups, dependency_checks, settings))
    recs.extend(_retention_recs(bucket_analyses, dependency_checks, settings))
    recs.extend(_consolidation_recs(overlaps, dependency_checks))
    recs.extend(_rightsizing_recs(vector_backends, bucket_analyses, dependency_checks, settings))
    return recs


def _lifecycle_recs(
    analyses: list[S3BucketAnalysis],
    checks: dict[str, DependencyCheck],
    settings: StorageOptimizationSettings,
) -> list[StorageRecommendation]:
    missing = [a for a in analyses if a.lifecycle_rules_present is False]
    noncurrent = [
        a
        for a in analyses
        if (a.noncurrent_version_bytes or 0) >= settings.noncurrent_version_bytes_threshold
    ]
    if not missing and not noncurrent:
        return []
    targets = {a.bucket_name for a in missing + noncurrent}
    return [
        StorageRecommendation(
            recommendation_id="storage-lifecycle-policies",
            category="lifecycle",
            title="Add or tighten S3 lifecycle policies for AI buckets",
            summary=(
                "AI-linked buckets lack lifecycle rules and/or retain large noncurrent version "
                "footprints. Prefer Inventory/Lens-backed transitions over ad-hoc deletion."
            ),
            severity="medium",
            quality_risks=[
                "Aggressive transitions can break Knowledge Base ingestion freshness.",
                "Never classify objects unused from LastModified alone.",
            ],
            migration_requirements=[
                "Draft lifecycle rules for noncurrent versions and incomplete multipart cleanup.",
                "Confirm Storage Class transitions with application owners.",
                "Do not apply changes from this tool; operators must update AWS separately.",
            ],
            validation_steps=[
                "Validate dependency checks for each bucket before archival.",
                "Compare Inventory object counts before/after rule rollout.",
                "Verify invocation-log retention meets compliance requirements.",
            ],
            dependency_checks=[checks[name] for name in sorted(targets) if name in checks],
            evidence={
                "missing_lifecycle": [a.bucket_name for a in missing],
                "high_noncurrent": [a.bucket_name for a in noncurrent],
            },
        )
    ]


def _multipart_recs(
    analyses: list[S3BucketAnalysis],
    settings: StorageOptimizationSettings,
) -> list[StorageRecommendation]:
    offenders = [
        a
        for a in analyses
        if (a.incomplete_multipart_uploads or 0) >= settings.incomplete_multipart_count_threshold
    ]
    if not offenders:
        return []
    return [
        StorageRecommendation(
            recommendation_id="storage-incomplete-multipart",
            category="lifecycle",
            title="Abort stale incomplete multipart uploads",
            summary=(
                f"{len(offenders)} AI-linked bucket(s) exceed the incomplete multipart threshold. "
                "Add abort-incomplete-multipart lifecycle rules."
            ),
            severity="low",
            quality_risks=["Aborting in-progress uploads can fail active large ingest jobs."],
            migration_requirements=[
                "Identify upload age threshold with data owners.",
                "Operators apply AbortIncompleteMultipartUpload lifecycle action outside this tool.",
            ],
            validation_steps=[
                "Re-list multipart uploads after policy adoption.",
                "Confirm ongoing KB ingest jobs are unaffected.",
            ],
            evidence={"buckets": [a.bucket_name for a in offenders]},
        )
    ]


def _dedup_recs(
    groups: list[DuplicateCandidateGroup],
    checks: dict[str, DependencyCheck],
    settings: StorageOptimizationSettings,
) -> list[StorageRecommendation]:
    strong = [
        g
        for g in groups
        if g.confidence in {DuplicateConfidence.CHECKSUM_MATCH, DuplicateConfidence.STRONG_METADATA}
    ]
    etag_only = [g for g in groups if g.confidence == DuplicateConfidence.ETAG_INCONCLUSIVE]
    recs: list[StorageRecommendation] = []
    if strong:
        recs.append(
            StorageRecommendation(
                recommendation_id="storage-deduplicate-checksum",
                category="deduplication",
                title="Review checksum-backed duplicate document candidates",
                summary=(
                    f"{len(strong)} duplicate group(s) share checksums or strong metadata. "
                    "Deduplicate only after dependency validation."
                ),
                severity="medium",
                quality_risks=[
                    "Removing a duplicate that is the sole KB source object breaks retrieval.",
                    "Metadata-only matches can be false positives.",
                ],
                migration_requirements=[
                    "Confirm checksum algorithm and object ownership.",
                    "Update Knowledge Base data-source prefixes if consolidating.",
                    "Never delete from this tool.",
                ],
                validation_steps=[
                    "Spot-check sample keys and re-run authorized retrieval evaluation if available.",
                    "Ensure dependency checks report no unvalidated active links.",
                ],
                dependency_checks=list(checks.values())[:10],
                evidence={
                    "strong_groups": len(strong),
                    "require_dependency_validation": settings.require_dependency_validation_for_delete_recs,
                },
            )
        )
    if etag_only:
        recs.append(
            StorageRecommendation(
                recommendation_id="storage-etag-inconclusive",
                category="deduplication",
                title="Do not delete based on ETag-only duplicate signals",
                summary=(
                    f"{len(etag_only)} group(s) share ETags only. Identical ETags do not prove "
                    "identical content for multipart or encrypted objects."
                ),
                severity="low",
                quality_risks=["False-positive deletions based on ETag alone."],
                migration_requirements=["Collect checksum-enabled inventory before dedupe decisions."],
                validation_steps=[
                    "Enable inventory checksum fields.",
                    "Re-run duplicate detection and ignore ETAG_INCONCLUSIVE groups for deletion.",
                ],
                evidence={"etag_groups": len(etag_only)},
            )
        )
    return recs


def _retention_recs(
    analyses: list[S3BucketAnalysis],
    checks: dict[str, DependencyCheck],
    settings: StorageOptimizationSettings,
) -> list[StorageRecommendation]:
    log_buckets = [
        a
        for a in analyses
        if any(role.value == "invocation_logs" for role in a.roles)
        and a.lifecycle_rules_present is False
    ]
    # Idle signal requires access activity — never LastModified-only.
    idle = [
        a
        for a in analyses
        if a.access_activity_status == MissingDataState.AVAILABLE
        and a.request_count is not None
        and a.request_count <= settings.idle_request_rate_threshold
    ]
    if not log_buckets and not idle:
        return []
    blocked = [
        checks[a.bucket_name]
        for a in idle
        if a.bucket_name in checks and checks[a.bucket_name].has_active_dependencies
    ]
    return [
        StorageRecommendation(
            recommendation_id="storage-retention-and-idle",
            category="retention",
            title="Apply retention to invocation logs and review low-access buckets",
            summary=(
                "Invocation-log buckets without lifecycle rules and/or buckets with measured "
                "low request activity may be candidates for retention/archive after dependency checks."
            ),
            severity="medium",
            quality_risks=[
                "Low request counts are not proof of unused documents.",
                "LastModified-only heuristics are intentionally rejected.",
            ],
            migration_requirements=[
                "Define compliance retention for invocation logs.",
                "Archive only after dependency validation passes.",
                "Do not delete objects from this codebase.",
            ],
            validation_steps=[
                "Confirm access metrics come from CloudWatch/Lens, not LastModified.",
                "Block archival when dependency checks report active KB/AgentCore links.",
            ],
            dependency_checks=blocked
            or [checks[a.bucket_name] for a in log_buckets if a.bucket_name in checks],
            evidence={
                "log_buckets": [a.bucket_name for a in log_buckets],
                "low_access_buckets": [a.bucket_name for a in idle],
            },
        )
    ]


def _consolidation_recs(
    overlaps: list[OverlapFinding],
    checks: dict[str, DependencyCheck],
) -> list[StorageRecommendation]:
    if not overlaps:
        return []
    return [
        StorageRecommendation(
            recommendation_id="storage-consolidate-overlapping-kb",
            category="consolidation",
            title="Consolidate overlapping Knowledge Base datasets",
            summary=(
                f"{len(overlaps)} overlap finding(s) show multiple Knowledge Bases sharing "
                "S3 prefixes or vector backends."
            ),
            severity="medium",
            confidence="medium",
            quality_risks=[
                "Consolidation can change retrieval scope and permissions.",
                "Shared vector indexes may intentionally isolate tenants via metadata filters.",
            ],
            implementation_steps=[
                "Map owners for each overlapping Knowledge Base.",
                "Plan metadata filters or prefix splits before merging.",
                "Never delete shared prefixes without dependency validation.",
            ],
            migration_requirements=[
                "Map owners for each overlapping Knowledge Base.",
                "Plan metadata filters or prefix splits before merging.",
            ],
            validation_steps=[
                "Compare retrieval quality on approved eval datasets after changes.",
                "Re-run storage overlap detection.",
            ],
            dependency_checks=[
                checks[key]
                for finding in overlaps
                for key in ([finding.shared_bucket] if finding.shared_bucket else [])
                if key in checks
            ],
            evidence={"overlap_ids": [o.finding_id for o in overlaps]},
        )
    ]


def _rightsizing_recs(
    backends: list[VectorBackendProfile],
    analyses: list[S3BucketAnalysis],
    checks: dict[str, DependencyCheck],
    settings: StorageOptimizationSettings,
) -> list[StorageRecommendation]:
    oversized = [
        b
        for b in backends
        if b.utilization is not None and b.utilization <= settings.oversized_utilization_threshold
    ]
    missing_util = [b for b in backends if b.utilization is None]
    if not oversized and not missing_util:
        return []
    return [
        StorageRecommendation(
            recommendation_id="storage-vector-rightsizing",
            category="right_sizing",
            title="Right-size idle or oversized vector backends",
            summary=(
                "Vector backends show low utilization and/or missing capacity telemetry. "
                "Consider smaller OpenSearch/Aurora footprints after dependency validation."
            ),
            severity="medium",
            quality_risks=[
                "Under-provisioning increases retrieval latency and throttle risk.",
                "Idle appearance may reflect sparse metric dimensions, not true inactivity.",
            ],
            migration_requirements=[
                "Capture baseline latency/error rates before scaling down.",
                "Validate Knowledge Base links for each backend.",
                "Perform capacity changes outside this read-only tool.",
            ],
            validation_steps=[
                "Re-measure utilization and retrieval latency after changes.",
                "Confirm no overlapping KB consolidations conflict with shrink plans.",
            ],
            dependency_checks=[checks[b.backend_id] for b in oversized if b.backend_id in checks],
            evidence={
                "oversized_backends": [b.backend_id for b in oversized],
                "missing_utilization": [b.backend_id for b in missing_util],
                "bucket_count": len(analyses),
            },
        )
    ]
