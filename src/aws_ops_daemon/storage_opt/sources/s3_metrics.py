"""CloudWatch S3 bucket metrics (object count, size, requests)."""

from __future__ import annotations

import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import StorageOptimizationSettings
from aws_ops_daemon.storage_opt.api_catalog import assert_storage_opt_operation_allowed
from aws_ops_daemon.storage_opt.query_controls import StorageQueryBudget

LOGGER = logging.getLogger("aws_ops_daemon.storage_opt.s3_metrics")


class S3CloudWatchMetricsCollector:
    def __init__(self, settings: StorageOptimizationSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def collect(
        self,
        *,
        target: SessionTarget,
        bucket_names: list[str],
        budget: StorageQueryBudget,
    ) -> dict[str, dict[str, float | None]]:
        if not self._settings.cloudwatch_metrics_enabled or not bucket_names:
            return {}
        assert_storage_opt_operation_allowed("cloudwatch", "GetMetricData")
        session = self._session_factory.create_target_session(target)
        client = session.client("cloudwatch", region_name=target.region)

        queries: list[dict[str, Any]] = []
        meta: dict[str, tuple[str, str]] = {}
        index = 0
        for bucket in bucket_names:
            for metric_name, stat, field in (
                ("NumberOfObjects", "Average", "object_count"),
                ("BucketSizeBytes", "Average", "total_bytes"),
                ("AllRequests", "Sum", "request_count"),
                ("BytesDownloaded", "Sum", "bytes_downloaded"),
            ):
                query_id = f"s{index}"
                index += 1
                dimensions = [{"Name": "BucketName", "Value": bucket}]
                if metric_name in {"NumberOfObjects", "BucketSizeBytes"}:
                    dimensions.append(
                        {
                            "Name": "StorageType",
                            "Value": "AllStorageTypes"
                            if metric_name == "NumberOfObjects"
                            else "StandardStorage",
                        }
                    )
                queries.append(
                    {
                        "Id": query_id,
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/S3",
                                "MetricName": metric_name,
                                "Dimensions": dimensions,
                            },
                            "Period": 86400,
                            "Stat": stat,
                        },
                        "ReturnData": True,
                    }
                )
                meta[query_id] = (bucket, field)

        aggregates: dict[str, dict[str, float | None]] = {
            bucket: {
                "object_count": None,
                "total_bytes": None,
                "request_count": None,
                "bytes_downloaded": None,
            }
            for bucket in bucket_names
        }

        for offset in range(0, len(queries), 100):
            batch = queries[offset : offset + 100]
            if not budget.can_issue_metric_queries(len(batch)):
                budget.notes.append("s3_metric_query_budget_exhausted")
                break
            try:
                response = client.get_metric_data(
                    MetricDataQueries=batch,
                    StartTime=budget.window_start,
                    EndTime=budget.window_end,
                )
                budget.record_metric_queries(len(batch))
            except Exception as exc:
                LOGGER.warning("S3 GetMetricData failed: %s", exc)
                budget.notes.append(f"s3_get_metric_data_failed:{type(exc).__name__}")
                continue
            for result in response.get("MetricDataResults") or []:
                query_id = result.get("Id")
                if not query_id or query_id not in meta:
                    continue
                bucket, field = meta[query_id]
                values = [float(v) for v in (result.get("Values") or [])]
                if not values:
                    continue
                aggregates[bucket][field] = sum(values) if field.endswith("count") or field.startswith("bytes") else values[-1]
                if field in {"object_count", "total_bytes"}:
                    aggregates[bucket][field] = values[-1]
        return aggregates
