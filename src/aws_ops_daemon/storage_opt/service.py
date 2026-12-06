"""AI storage optimization orchestration service."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from aws_ops_daemon.aws.guards import ensure_read_only
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.inventory.concurrency import run_bounded
from aws_ops_daemon.inventory.models import DependencyEdge, InventoryResource
from aws_ops_daemon.inventory.repository import InventoryRepository
from aws_ops_daemon.schemas.common import MissingDataState
from aws_ops_daemon.storage_opt.api_catalog import (
    assert_source_document_download_authorized,
    assert_storage_opt_operation_allowed,
    validate_storage_opt_api_catalog,
)
from aws_ops_daemon.storage_opt.association import (
    associate_ai_storage_resources,
    find_overlapping_knowledge_base_datasets,
)
from aws_ops_daemon.storage_opt.dependencies import validate_storage_dependencies
from aws_ops_daemon.storage_opt.duplicates import detect_duplicate_groups
from aws_ops_daemon.storage_opt.kb_attribution import attribute_storage_to_knowledge_bases
from aws_ops_daemon.storage_opt.models import (
    AiS3Resource,
    OverlapFinding,
    StorageCoverageReport,
    StorageOptimizationSnapshot,
    VectorBackendProfile,
)
from aws_ops_daemon.storage_opt.query_controls import StorageQueryBudget, resolve_storage_window
from aws_ops_daemon.storage_opt.recommendations import generate_storage_recommendations
from aws_ops_daemon.storage_opt.repository import StorageOptimizationRepository, snapshot_state
from aws_ops_daemon.storage_opt.sources.s3_buckets import S3BucketMetadataCollector
from aws_ops_daemon.storage_opt.sources.s3_inventory import S3InventoryCollector
from aws_ops_daemon.storage_opt.sources.s3_metrics import S3CloudWatchMetricsCollector
from aws_ops_daemon.storage_opt.sources.storage_lens import StorageLensCollector
from aws_ops_daemon.storage_opt.sources.vector_metrics import VectorBackendMetricsCollector

LOGGER = logging.getLogger("aws_ops_daemon.storage_opt")


class StorageOptimizationService:
    """Analyze AI-linked S3 and vector storage without mutating AWS resources."""

    def __init__(
        self,
        config: AppConfig,
        session_factory: AwsSessionFactory | None = None,
        repository: StorageOptimizationRepository | None = None,
        inventory_repository: InventoryRepository | None = None,
    ) -> None:
        self._config = config
        self._session_factory = session_factory or AwsSessionFactory()
        self._repository = repository or StorageOptimizationRepository(config.storage.sqlite_path)
        self._inventory_repository = inventory_repository or InventoryRepository(
            config.storage.sqlite_path
        )

    def analyze(
        self,
        *,
        persist: bool = True,
        provided_resources: list[InventoryResource] | None = None,
        provided_edges: list[DependencyEdge] | None = None,
    ) -> StorageOptimizationSnapshot:
        ensure_read_only(self._config)
        if not self._config.features.storage_optimization:
            return StorageOptimizationSnapshot(
                snapshot_id=str(uuid.uuid4()),
                state=MissingDataState.MISSING,
                summary="storage_optimization feature flag is disabled",
            )
        validate_storage_opt_api_catalog()
        # Hard gate: never download source documents unless explicitly authorized.
        if self._config.storage_optimization.allow_download_source_documents:
            assert_source_document_download_authorized(allow=True)
        else:
            # Ensure the authorization helper remains the single choke point.
            try:
                assert_source_document_download_authorized(allow=False)
            except PermissionError:
                pass

        self._repository.initialize()
        self._inventory_repository.initialize()

        inventory_resources, edges = self._load_inventory(provided_resources, provided_edges)
        errors: list[str] = []
        notes: list[str] = []
        all_s3: list[AiS3Resource] = []
        all_vectors: list[VectorBackendProfile] = []
        all_bucket_analyses = []
        inventory_rows: list[dict] = []

        targets = [
            SessionTarget(account=account, region=region)
            for account in self._config.aws.accounts
            if account.enabled
            for region in account.regions
        ]
        lookback = self._config.aws.collection.default_lookback_hours
        bucket_collector = S3BucketMetadataCollector(
            self._config.storage_optimization, self._session_factory
        )
        inventory_collector = S3InventoryCollector(
            self._config.storage_optimization, self._session_factory
        )
        lens_collector = StorageLensCollector(
            self._config.storage_optimization, self._session_factory
        )
        metrics_collector = S3CloudWatchMetricsCollector(
            self._config.storage_optimization, self._session_factory
        )
        vector_collector = VectorBackendMetricsCollector(
            self._config.storage_optimization, self._session_factory
        )

        def _collect_target(target: SessionTarget) -> dict[str, object]:
            watermark = self._repository.get_watermark(target.account.account_id, target.region)
            start, end, incremental = resolve_storage_window(
                self._config.storage_optimization,
                lookback_hours=lookback,
                watermark=watermark,
            )
            budget = StorageQueryBudget(
                settings=self._config.storage_optimization,
                window_start=start,
                window_end=end,
                incremental=incremental,
            )
            result: dict[str, object] = {
                "target": target,
                "budget": budget,
                "s3": [],
                "vectors": [],
                "analyses": [],
                "inventory_rows": [],
                "error": None,
            }
            try:
                regional_resources = [
                    resource
                    for resource in inventory_resources
                    if resource.account_id == target.account.account_id
                    and resource.region == target.region
                ]
                invocation_buckets = self._discover_invocation_log_buckets(target)
                s3_resources, vectors = associate_ai_storage_resources(
                    regional_resources,
                    self._config.storage_optimization,
                    invocation_log_buckets=invocation_buckets,
                )
                if self._config.storage_optimization.discover_from_live_apis:
                    live_vectors = self._discover_live_vector_backends(target, vectors)
                    vectors = live_vectors
                bucket_names = sorted({item.bucket_name for item in s3_resources})
                metric_aggregates = metrics_collector.collect(
                    target=target, bucket_names=bucket_names, budget=budget
                )
                analyses = bucket_collector.collect(
                    target=target,
                    resources=s3_resources,
                    budget=budget,
                    metric_aggregates=metric_aggregates,
                )
                lens_collector.enrich(target=target, analyses=analyses, budget=budget)
                rows = inventory_collector.enrich(target=target, analyses=analyses, budget=budget)
                vectors = vector_collector.enrich(target=target, backends=vectors, budget=budget)
                result["s3"] = s3_resources
                result["vectors"] = vectors
                result["analyses"] = analyses
                result["inventory_rows"] = rows
            except Exception as exc:
                LOGGER.exception(
                    "storage optimization failed for %s/%s",
                    target.account.account_id,
                    target.region,
                )
                result["error"] = (
                    f"{target.account.account_id}/{target.region}:{type(exc).__name__}:{exc}"
                )
            return result

        if targets:
            collected = run_bounded(
                targets,
                _collect_target,
                max_workers=min(
                    self._config.aws.collection.max_parallel_accounts
                    * self._config.aws.collection.max_parallel_regions,
                    max(1, len(targets)),
                ),
            )
            for item in collected:
                budget = item["budget"]
                assert isinstance(budget, StorageQueryBudget)
                notes.extend(budget.notes)
                if item["error"]:
                    errors.append(str(item["error"]))
                all_s3.extend(item["s3"])  # type: ignore[arg-type]
                all_vectors.extend(item["vectors"])  # type: ignore[arg-type]
                all_bucket_analyses.extend(item["analyses"])  # type: ignore[arg-type]
                inventory_rows.extend(item["inventory_rows"])  # type: ignore[arg-type]
                target = item["target"]
                assert isinstance(target, SessionTarget)
                if persist and item["error"] is None:
                    self._repository.set_watermark(
                        target.account.account_id, target.region, budget.window_end
                    )
        elif inventory_resources:
            # Offline / synthetic path using inventory only.
            all_s3, all_vectors = associate_ai_storage_resources(
                inventory_resources, self._config.storage_optimization
            )

        duplicates = detect_duplicate_groups(inventory_rows, self._config.storage_optimization)
        raw_overlaps = find_overlapping_knowledge_base_datasets(all_s3, all_vectors)
        overlaps = [
            OverlapFinding(
                finding_id=f"overlap-{index}",
                knowledge_base_ids=list(item.get("knowledge_base_ids") or []),
                shared_bucket=item.get("shared_bucket"),
                shared_prefixes=list(item.get("shared_prefixes") or []),
                shared_vector_backend_id=item.get("shared_vector_backend_id"),
                confidence="inferred",
                summary=(
                    "Multiple Knowledge Bases share storage"
                    if item.get("kind") == "s3"
                    else "Multiple Knowledge Bases share a vector backend"
                ),
                evidence=item,
            )
            for index, item in enumerate(raw_overlaps, start=1)
        ]
        dependency_checks = validate_storage_dependencies(
            s3_resources=all_s3,
            vector_backends=all_vectors,
            inventory_resources=inventory_resources,
            edges=edges,
        )
        kb_storage = attribute_storage_to_knowledge_bases(
            s3_resources=all_s3,
            bucket_analyses=all_bucket_analyses,
            vector_backends=all_vectors,
        )
        recommendations = generate_storage_recommendations(
            bucket_analyses=all_bucket_analyses,
            duplicate_groups=duplicates,
            vector_backends=all_vectors,
            overlaps=overlaps,
            dependency_checks=dependency_checks,
            settings=self._config.storage_optimization,
        )
        coverage = StorageCoverageReport(
            ai_s3_resources=len(all_s3),
            buckets_analyzed=len(all_bucket_analyses),
            vector_backends=len(all_vectors),
            missing_inventory_reports=sum(
                1 for a in all_bucket_analyses if a.inventory_configured is False
            ),
            missing_access_activity=sum(
                1
                for a in all_bucket_analyses
                if a.access_activity_status == MissingDataState.MISSING
            ),
            full_scans_skipped=sum(
                1 for note in notes if note.startswith("full_scan_skipped:")
            ),
            source_document_downloads=0,
            notes=notes,
        )
        total_bytes = sum(a.total_bytes or 0.0 for a in all_bucket_analyses)
        vector_bytes = sum(v.storage_bytes or 0.0 for v in all_vectors)
        # Duplicate reclaimable estimate: keep one object per group.
        reclaimable_gb = 0.0
        for group in duplicates:
            if group.confidence.value not in {"checksum_match", "strong_metadata"}:
                continue
            if group.total_bytes is None or group.object_count < 2:
                continue
            reclaimable_gb += (group.total_bytes * (group.object_count - 1) / group.object_count) / (
                1024.0**3
            )
        metrics = {
            "ai_s3_resources": float(len(all_s3)),
            "buckets_analyzed": float(len(all_bucket_analyses)),
            "vector_backends": float(len(all_vectors)),
            "duplicate_groups": float(len(duplicates)),
            "overlap_findings": float(len(overlaps)),
            "kb_storage_attribution_rows": float(len(kb_storage)),
            "recommendation_count": float(len(recommendations)),
            "incomplete_multipart_total": float(
                sum(a.incomplete_multipart_uploads or 0 for a in all_bucket_analyses)
            ),
            "source_document_downloads": 0.0,
            "total_storage_gb": total_bytes / (1024.0**3) if total_bytes else 0.0,
            "vector_storage_gb": vector_bytes / (1024.0**3) if vector_bytes else 0.0,
            "reclaimable_storage_gb": reclaimable_gb,
            # USD withheld without verified storage Pricing/CUR rates.
            "estimated_reclaimable_storage_spend_usd": 0.0,
            "estimated_vector_storage_spend_usd": 0.0,
        }
        has_data = bool(all_s3 or all_vectors or all_bucket_analyses)
        state = snapshot_state(has_data, errors)
        summary = (
            f"Storage optimization snapshot with {len(all_s3)} AI S3 resources, "
            f"{len(all_bucket_analyses)} bucket analyses, {len(all_vectors)} vector backends, "
            f"{len(duplicates)} duplicate groups, {len(overlaps)} KB overlaps, "
            f"{len(kb_storage)} KB storage attributions, {len(recommendations)} recommendations. "
            "No AWS resources were modified; source documents were not downloaded."
        )
        if errors:
            summary += f" Partial failures: {len(errors)}."

        snapshot = StorageOptimizationSnapshot(
            snapshot_id=str(uuid.uuid4()),
            created_at=datetime.now(UTC),
            state=state,
            ai_s3_resources=all_s3,
            bucket_analyses=all_bucket_analyses,
            duplicate_groups=duplicates,
            vector_backends=all_vectors,
            overlaps=overlaps,
            kb_storage_attributions=kb_storage,
            recommendations=recommendations,
            coverage=coverage,
            metrics=metrics,
            labels={
                "analysis_mode": "bedrock_kb_associated_storage",
                "mutations": "never",
                "source_downloads": "never_by_default",
            },
            summary=summary,
            errors=errors,
        )
        if persist:
            self._repository.save_snapshot(snapshot)
        return snapshot

    def _load_inventory(
        self,
        provided_resources: list[InventoryResource] | None,
        provided_edges: list[DependencyEdge] | None,
    ) -> tuple[list[InventoryResource], list[DependencyEdge]]:
        if provided_resources is not None:
            return provided_resources, provided_edges or []
        if not self._config.storage_optimization.use_inventory_snapshots:
            return [], []
        latest = self._inventory_repository.latest_snapshot_summary()
        if latest is None:
            return [], []
        snapshot_id = str(latest["snapshot_id"])
        return (
            self._inventory_repository.list_resources(snapshot_id),
            self._inventory_repository.list_edges(snapshot_id),
        )

    def _discover_invocation_log_buckets(
        self, target: SessionTarget
    ) -> list[tuple[str, str | None, str, str]]:
        if not self._config.storage_optimization.include_invocation_log_buckets:
            return []
        found: list[tuple[str, str | None, str, str]] = []
        # Approved prompt destinations.
        for dest in self._config.prompts.approved_s3_destinations:
            found.append(
                (
                    dest.bucket,
                    dest.key_prefix or None,
                    target.account.account_id,
                    dest.region or target.region,
                )
            )
        if not self._config.storage_optimization.discover_from_live_apis:
            return found
        try:
            assert_storage_opt_operation_allowed(
                "bedrock", "GetModelInvocationLoggingConfiguration"
            )
            session = self._session_factory.create_target_session(target)
            client = session.client("bedrock", region_name=target.region)
            response = client.get_model_invocation_logging_configuration()
            s3 = ((response.get("loggingConfig") or {}).get("s3Config") or {})
            bucket = s3.get("bucketName")
            if bucket:
                found.append(
                    (
                        str(bucket),
                        str(s3.get("keyPrefix") or "") or None,
                        target.account.account_id,
                        target.region,
                    )
                )
        except Exception as exc:
            LOGGER.info("invocation log discovery skipped: %s", exc)
        return found

    def _discover_live_vector_backends(
        self,
        target: SessionTarget,
        existing: list[VectorBackendProfile],
    ) -> list[VectorBackendProfile]:
        # Live discovery is additive through metrics collector refresh paths.
        return existing
