"""Collect S3 bucket metadata without full-bucket scans or mutations."""

from __future__ import annotations

import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import StorageOptimizationSettings
from aws_ops_daemon.storage_opt.api_catalog import assert_storage_opt_operation_allowed
from aws_ops_daemon.storage_opt.models import AiS3Resource, S3BucketAnalysis
from aws_ops_daemon.storage_opt.query_controls import StorageQueryBudget
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.storage_opt.s3_buckets")


class S3BucketMetadataCollector:
    def __init__(self, settings: StorageOptimizationSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def collect(
        self,
        *,
        target: SessionTarget,
        resources: list[AiS3Resource],
        budget: StorageQueryBudget,
        metric_aggregates: dict[str, dict[str, float | None]] | None = None,
    ) -> list[S3BucketAnalysis]:
        buckets = sorted({resource.bucket_name for resource in resources})
        if not buckets:
            return []
        session = self._session_factory.create_target_session(target)
        client = session.client("s3", region_name=target.region)
        roles_by_bucket: dict[str, list] = {}
        for resource in resources:
            roles_by_bucket.setdefault(resource.bucket_name, [])
            for role in resource.roles:
                if role not in roles_by_bucket[resource.bucket_name]:
                    roles_by_bucket[resource.bucket_name].append(role)

        analyses: list[S3BucketAnalysis] = []
        metrics = metric_aggregates or {}
        for bucket in buckets:
            analysis = S3BucketAnalysis(
                bucket_name=bucket,
                account_id=target.account.account_id,
                region=target.region,
                roles=list(roles_by_bucket.get(bucket) or []),
            )
            try:
                self._enrich_bucket(client, analysis, budget)
            except Exception as exc:
                LOGGER.warning("bucket metadata collection failed for %s: %s", bucket, exc)
                analysis.notes.append(f"metadata_error:{type(exc).__name__}")
            bucket_metrics = metrics.get(bucket) or {}
            if bucket_metrics.get("object_count") is not None:
                analysis.object_count = bucket_metrics.get("object_count")
                analysis.size_source = analysis.size_source or "cloudwatch"
            if bucket_metrics.get("total_bytes") is not None:
                analysis.total_bytes = bucket_metrics.get("total_bytes")
                analysis.size_source = analysis.size_source or "cloudwatch"
            if bucket_metrics.get("request_count") is not None:
                analysis.request_count = bucket_metrics.get("request_count")
                analysis.access_activity_status = MissingDataState.AVAILABLE
            if bucket_metrics.get("bytes_downloaded") is not None:
                analysis.bytes_downloaded = bucket_metrics.get("bytes_downloaded")
                analysis.access_activity_status = MissingDataState.AVAILABLE
            analyses.append(analysis)
        return analyses

    def _enrich_bucket(self, client: Any, analysis: S3BucketAnalysis, budget: StorageQueryBudget) -> None:
        assert_storage_opt_operation_allowed("s3", "GetBucketVersioning")
        try:
            versioning = client.get_bucket_versioning(Bucket=analysis.bucket_name) or {}
            analysis.versioning_status = str(versioning.get("Status") or "Disabled")
        except Exception as exc:
            analysis.notes.append(f"versioning_unavailable:{type(exc).__name__}")

        assert_storage_opt_operation_allowed("s3", "GetBucketLifecycleConfiguration")
        try:
            lifecycle = client.get_bucket_lifecycle_configuration(Bucket=analysis.bucket_name) or {}
            rules = lifecycle.get("Rules") or []
            analysis.lifecycle_rules_present = bool(rules)
            analysis.lifecycle_rule_count = len(rules)
        except Exception as exc:
            # NoSuchLifecycleConfiguration is expected.
            analysis.lifecycle_rules_present = False
            analysis.lifecycle_rule_count = 0
            analysis.notes.append(f"lifecycle:{type(exc).__name__}")

        assert_storage_opt_operation_allowed("s3", "ListBucketInventoryConfigurations")
        try:
            inventory = client.list_bucket_inventory_configurations(Bucket=analysis.bucket_name) or {}
            configs = inventory.get("InventoryConfigurationList") or []
            analysis.inventory_configured = bool(configs)
            analysis.evidence["inventory_ids"] = [
                item.get("Id") for item in configs if item.get("Id")
            ]
        except Exception as exc:
            analysis.inventory_configured = None
            analysis.notes.append(f"inventory_list:{type(exc).__name__}")

        assert_storage_opt_operation_allowed("s3", "ListMultipartUploads")
        try:
            multipart = client.list_multipart_uploads(
                Bucket=analysis.bucket_name,
                MaxUploads=min(1000, self._settings.max_multipart_uploads_listed),
            )
            uploads = multipart.get("Uploads") or []
            analysis.incomplete_multipart_uploads = len(uploads)
            budget.multipart_listed += len(uploads)
            if multipart.get("IsTruncated"):
                analysis.notes.append("multipart_list_truncated")
        except Exception as exc:
            analysis.incomplete_multipart_uploads = None
            analysis.notes.append(f"multipart:{type(exc).__name__}")

        if self._settings.allow_list_objects_sample:
            self._optional_sample(client, analysis, budget)
        else:
            budget.notes.append(f"full_scan_skipped:{analysis.bucket_name}")
            analysis.notes.append("full_bucket_scan_skipped_prefer_inventory_or_lens")

    def _optional_sample(self, client: Any, analysis: S3BucketAnalysis, budget: StorageQueryBudget) -> None:
        assert_storage_opt_operation_allowed("s3", "ListObjectsV2")
        try:
            response = client.list_objects_v2(
                Bucket=analysis.bucket_name,
                MaxKeys=self._settings.max_list_objects_sample,
            )
            contents = response.get("Contents") or []
            budget.list_objects_sampled += len(contents)
            analysis.evidence["sample_object_count"] = len(contents)
            analysis.notes.append(
                "bounded_list_objects_sample_only; not authoritative for totals"
            )
        except Exception as exc:
            analysis.notes.append(f"list_objects_sample:{type(exc).__name__}")
