"""Collect utilization metrics for discovered vector backends."""

from __future__ import annotations

import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import StorageOptimizationSettings
from aws_ops_daemon.storage_opt.api_catalog import assert_storage_opt_operation_allowed
from aws_ops_daemon.storage_opt.models import VectorBackendKind, VectorBackendProfile
from aws_ops_daemon.storage_opt.query_controls import StorageQueryBudget
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.storage_opt.vector_metrics")


class VectorBackendMetricsCollector:
    def __init__(self, settings: StorageOptimizationSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def enrich(
        self,
        *,
        target: SessionTarget,
        backends: list[VectorBackendProfile],
        budget: StorageQueryBudget,
    ) -> list[VectorBackendProfile]:
        if not backends:
            return []
        session = self._session_factory.create_target_session(target)
        self._refresh_opensearch_serverless(session, backends, budget)
        self._refresh_opensearch_managed(session, backends, budget)
        self._refresh_rds(session, backends, budget)
        self._refresh_s3_vectors(session, backends, budget)
        if self._settings.cloudwatch_metrics_enabled:
            self._apply_cloudwatch(session, target, backends, budget)
        return backends

    def _refresh_opensearch_serverless(
        self, session: Any, backends: list[VectorBackendProfile], budget: StorageQueryBudget
    ) -> None:
        aoss = [b for b in backends if b.kind == VectorBackendKind.OPENSEARCH_SERVERLESS]
        if not aoss:
            return
        assert_storage_opt_operation_allowed("opensearchserverless", "BatchGetCollection")
        client = session.client("opensearchserverless")
        ids = []
        for backend in aoss:
            # resource ids look like kind:account:region:identifier
            identifier = backend.arn or backend.name or backend.backend_id.split(":")[-1]
            if identifier:
                ids.append(identifier if not str(identifier).startswith("arn:") else backend.name)
        ids = [str(i) for i in ids if i]
        # Prefer collection ids from evidence/name when ARNs are present.
        collection_ids = []
        for backend in aoss:
            name = backend.name
            if name and not str(name).startswith("arn:"):
                collection_ids.append(str(name))
            elif backend.arn and "collection/" in backend.arn:
                collection_ids.append(backend.arn.rsplit("/", 1)[-1])
        collection_ids = sorted(set(collection_ids))
        if not collection_ids:
            budget.notes.append("aoss_collection_ids_unavailable")
            return
        try:
            response = client.batch_get_collection(ids=collection_ids[:100])
        except Exception as exc:
            LOGGER.warning("BatchGetCollection failed: %s", exc)
            budget.notes.append(f"aoss_batch_get_failed:{type(exc).__name__}")
            return
        details = {
            str(item.get("id") or item.get("name")): item
            for item in (response.get("collectionDetails") or [])
        }
        for backend in aoss:
            key = None
            if backend.name and backend.name in details:
                key = backend.name
            elif backend.arn and backend.arn.rsplit("/", 1)[-1] in details:
                key = backend.arn.rsplit("/", 1)[-1]
            detail = details.get(key or "")
            if not detail:
                backend.status = MissingDataState.PARTIAL
                continue
            backend.evidence["collection_status"] = detail.get("status")
            backend.evidence["collection_type"] = detail.get("type")
            backend.status = MissingDataState.AVAILABLE

        try:
            assert_storage_opt_operation_allowed("opensearchserverless", "ListLifecyclePolicies")
            policies = client.list_lifecycle_policies(type="retention")
            budget.notes.append(
                f"aoss_lifecycle_policies:{len(policies.get('lifecyclePolicySummaries') or [])}"
            )
        except Exception as exc:
            budget.notes.append(f"aoss_lifecycle_list:{type(exc).__name__}")

    def _refresh_opensearch_managed(
        self, session: Any, backends: list[VectorBackendProfile], budget: StorageQueryBudget
    ) -> None:
        managed = [b for b in backends if b.kind == VectorBackendKind.OPENSEARCH_MANAGED]
        if not managed:
            return
        assert_storage_opt_operation_allowed("opensearch", "DescribeDomain")
        client = session.client("opensearch")
        for backend in managed:
            domain = backend.name or (backend.arn.rsplit("/", 1)[-1] if backend.arn else None)
            if not domain:
                continue
            try:
                detail = (client.describe_domain(DomainName=domain) or {}).get("DomainStatus") or {}
            except Exception as exc:
                backend.notes.append(f"describe_domain:{type(exc).__name__}")
                continue
            cluster = detail.get("ClusterConfig") or {}
            ebs = detail.get("EBSOptions") or {}
            instance_count = float(cluster.get("InstanceCount") or 0)
            volume = float(ebs.get("VolumeSize") or 0)
            backend.capacity_units = instance_count
            backend.storage_bytes = volume * 1_000_000_000 if volume else None
            backend.evidence["instance_type"] = cluster.get("InstanceType")
            backend.evidence["dedicated_master"] = cluster.get("DedicatedMasterEnabled")
            backend.status = MissingDataState.AVAILABLE

    def _refresh_rds(
        self, session: Any, backends: list[VectorBackendProfile], budget: StorageQueryBudget
    ) -> None:
        rds_backends = [b for b in backends if b.kind == VectorBackendKind.AURORA_POSTGRESQL]
        if not rds_backends:
            return
        assert_storage_opt_operation_allowed("rds", "DescribeDBClusters")
        client = session.client("rds")
        try:
            clusters = (client.describe_db_clusters() or {}).get("DBClusters") or []
        except Exception as exc:
            budget.notes.append(f"rds_describe_clusters:{type(exc).__name__}")
            return
        by_arn = {item.get("DBClusterArn"): item for item in clusters}
        for backend in rds_backends:
            detail = by_arn.get(backend.arn)
            if not detail and backend.name:
                detail = next((c for c in clusters if c.get("DBClusterIdentifier") == backend.name), None)
            if not detail:
                backend.status = MissingDataState.PARTIAL
                backend.notes.append("rds_cluster_not_matched")
                continue
            backend.capacity_units = float(len(detail.get("DBClusterMembers") or []))
            backend.storage_bytes = (
                float(detail["AllocatedStorage"]) * 1_000_000_000
                if detail.get("AllocatedStorage") is not None
                else None
            )
            backend.evidence["engine"] = detail.get("Engine")
            backend.evidence["engine_mode"] = detail.get("EngineMode")
            backend.evidence["serverless_v2"] = bool(detail.get("ServerlessV2ScalingConfiguration"))
            backend.status = MissingDataState.AVAILABLE

    def _refresh_s3_vectors(
        self, session: Any, backends: list[VectorBackendProfile], budget: StorageQueryBudget
    ) -> None:
        vector_buckets = [b for b in backends if b.kind == VectorBackendKind.S3_VECTORS]
        if not vector_buckets:
            return
        assert_storage_opt_operation_allowed("s3vectors", "ListVectorBuckets")
        try:
            client = session.client("s3vectors")
            response = client.list_vector_buckets()
            names = {
                item.get("vectorBucketName") or item.get("name")
                for item in (response.get("vectorBuckets") or response.get("buckets") or [])
            }
            for backend in vector_buckets:
                if backend.name in names or (backend.arn and backend.arn in names):
                    backend.status = MissingDataState.AVAILABLE
                else:
                    backend.status = MissingDataState.PARTIAL
                    backend.notes.append("s3_vector_bucket_not_listed")
        except Exception as exc:
            budget.notes.append(f"s3vectors_list:{type(exc).__name__}")

    def _apply_cloudwatch(
        self,
        session: Any,
        target: SessionTarget,
        backends: list[VectorBackendProfile],
        budget: StorageQueryBudget,
    ) -> None:
        assert_storage_opt_operation_allowed("cloudwatch", "GetMetricData")
        client = session.client("cloudwatch", region_name=target.region)
        queries: list[dict[str, Any]] = []
        meta: dict[str, str] = {}
        for index, backend in enumerate(backends):
            namespace, metric_name, dim_name, dim_value = _metric_identity(backend)
            if not namespace or not dim_value:
                continue
            query_id = f"v{index}"
            queries.append(
                {
                    "Id": query_id,
                    "MetricStat": {
                        "Metric": {
                            "Namespace": namespace,
                            "MetricName": metric_name,
                            "Dimensions": [{"Name": dim_name, "Value": dim_value}],
                        },
                        "Period": 3600,
                        "Stat": "Average",
                    },
                    "ReturnData": True,
                }
            )
            meta[query_id] = backend.backend_id

        by_id = {b.backend_id: b for b in backends}
        for offset in range(0, len(queries), 100):
            batch = queries[offset : offset + 100]
            if not budget.can_issue_metric_queries(len(batch)):
                budget.notes.append("vector_metric_query_budget_exhausted")
                break
            try:
                response = client.get_metric_data(
                    MetricDataQueries=batch,
                    StartTime=budget.window_start,
                    EndTime=budget.window_end,
                )
                budget.record_metric_queries(len(batch))
            except Exception as exc:
                budget.notes.append(f"vector_get_metric_data:{type(exc).__name__}")
                continue
            for result in response.get("MetricDataResults") or []:
                backend = by_id.get(meta.get(result.get("Id") or "") or "")
                if backend is None:
                    continue
                values = [float(v) for v in (result.get("Values") or [])]
                if not values:
                    continue
                backend.utilization = values[-1] / 100.0 if values[-1] > 1 else values[-1]
                backend.compute_metric = sum(values) / len(values)
                backend.request_count = float(len(values))


def _metric_identity(backend: VectorBackendProfile) -> tuple[str | None, str, str, str | None]:
    if backend.kind == VectorBackendKind.OPENSEARCH_SERVERLESS:
        value = backend.name or (backend.arn.rsplit("/", 1)[-1] if backend.arn else None)
        return "AWS/AOSS", "SearchRequestErrors", "CollectionId", value
    if backend.kind == VectorBackendKind.OPENSEARCH_MANAGED:
        value = backend.name
        return "AWS/ES", "CPUUtilization", "DomainName", value
    if backend.kind == VectorBackendKind.AURORA_POSTGRESQL:
        value = backend.name
        return "AWS/RDS", "CPUUtilization", "DBClusterIdentifier", value
    return None, "CPUUtilization", "Name", None
