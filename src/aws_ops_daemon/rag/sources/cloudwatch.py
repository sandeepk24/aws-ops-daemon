"""CloudWatch metrics for Knowledge Base retrieval (read-only, passive)."""

from __future__ import annotations

import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.rag.api_catalog import assert_rag_operation_allowed
from aws_ops_daemon.rag.query_controls import RagQueryBudget

LOGGER = logging.getLogger("aws_ops_daemon.rag.cloudwatch")

_RETRIEVAL_METRIC_NAMES = (
    "KnowledgeBaseInvocations",
    "RetrievalLatency",
    "NumberOfDataSourcesQueried",
    "InvocationClientErrors",
    "InvocationServerErrors",
    "InvocationThrottles",
)


class KnowledgeBaseMetricsCollector:
    """Collect KB-oriented CloudWatch series without initiating retrieval."""

    def __init__(self, settings: RagSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def collect(
        self,
        *,
        target: SessionTarget,
        knowledge_base_ids: list[str],
        budget: RagQueryBudget,
    ) -> dict[str, dict[str, float | None]]:
        """Return per-KB aggregates: invocations, latency_ms, error_count, throttle_count."""
        if not self._settings.cloudwatch_metrics_enabled:
            budget.notes.append("cloudwatch_metrics_disabled")
            return {}
        assert_rag_operation_allowed("cloudwatch", "ListMetrics")
        assert_rag_operation_allowed("cloudwatch", "GetMetricData")

        session = self._session_factory.create_target_session(target)
        client = session.client("cloudwatch", region_name=target.region)

        discovered = self._discover_metrics(client, knowledge_base_ids, budget)
        if not discovered:
            budget.notes.append("no_kb_cloudwatch_metrics_discovered")
            return {}

        return self._get_metric_data(client, discovered, budget)

    def _discover_metrics(
        self,
        client: Any,
        knowledge_base_ids: list[str],
        budget: RagQueryBudget,
    ) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        kb_filter = set(knowledge_base_ids)
        for namespace in self._settings.preferred_metric_namespaces:
            try:
                paginator = client.get_paginator("list_metrics")
                for page in paginator.paginate(Namespace=namespace):
                    for metric in page.get("Metrics") or []:
                        name = metric.get("MetricName")
                        if name not in _RETRIEVAL_METRIC_NAMES:
                            continue
                        dims = {d["Name"]: d["Value"] for d in metric.get("Dimensions") or []}
                        kb_id = dims.get("KnowledgeBaseId") or dims.get("KnowledgeBaseID")
                        if kb_filter and kb_id and kb_id not in kb_filter:
                            continue
                        found.append(
                            {
                                "Namespace": namespace,
                                "MetricName": name,
                                "Dimensions": metric.get("Dimensions") or [],
                                "knowledge_base_id": kb_id,
                            }
                        )
            except Exception as exc:
                LOGGER.warning("ListMetrics failed for %s: %s", namespace, exc)
                budget.notes.append(f"list_metrics_failed:{namespace}:{type(exc).__name__}")
        return found

    def _get_metric_data(
        self,
        client: Any,
        metrics: list[dict[str, Any]],
        budget: RagQueryBudget,
    ) -> dict[str, dict[str, float | None]]:
        aggregates: dict[str, dict[str, float | None]] = {}
        queries: list[dict[str, Any]] = []
        meta: dict[str, dict[str, Any]] = {}

        for index, metric in enumerate(metrics):
            query_id = f"m{index}"
            statistic = "Average" if metric["MetricName"] == "RetrievalLatency" else "Sum"
            queries.append(
                {
                    "Id": query_id,
                    "MetricStat": {
                        "Metric": {
                            "Namespace": metric["Namespace"],
                            "MetricName": metric["MetricName"],
                            "Dimensions": metric["Dimensions"],
                        },
                        "Period": 3600,
                        "Stat": statistic,
                    },
                    "ReturnData": True,
                }
            )
            meta[query_id] = metric

        for offset in range(0, len(queries), 100):
            batch = queries[offset : offset + 100]
            if not budget.can_issue_metric_queries(len(batch)):
                budget.skip_metric_queries(len(batch), "metric query budget exhausted")
                break
            try:
                response = client.get_metric_data(
                    MetricDataQueries=batch,
                    StartTime=budget.window_start,
                    EndTime=budget.window_end,
                )
                budget.record_metric_queries(len(batch))
            except Exception as exc:
                LOGGER.warning("GetMetricData failed: %s", exc)
                budget.notes.append(f"get_metric_data_failed:{type(exc).__name__}")
                continue

            for result in response.get("MetricDataResults") or []:
                query_id = result.get("Id")
                info = meta.get(query_id or "")
                if not info:
                    continue
                values = [float(v) for v in (result.get("Values") or [])]
                if not values:
                    continue
                kb_key = info.get("knowledge_base_id") or "_account"
                bucket = aggregates.setdefault(
                    kb_key,
                    {
                        "invocations": 0.0,
                        "latency_ms": None,
                        "error_count": 0.0,
                        "throttle_count": 0.0,
                        "data_sources_queried": None,
                    },
                )
                name = info["MetricName"]
                total = sum(values)
                avg = total / len(values)
                if name == "KnowledgeBaseInvocations":
                    bucket["invocations"] = float(bucket["invocations"] or 0.0) + total
                elif name == "RetrievalLatency":
                    bucket["latency_ms"] = avg
                elif name in {"InvocationClientErrors", "InvocationServerErrors"}:
                    bucket["error_count"] = float(bucket["error_count"] or 0.0) + total
                elif name == "InvocationThrottles":
                    bucket["throttle_count"] = float(bucket["throttle_count"] or 0.0) + total
                elif name == "NumberOfDataSourcesQueried":
                    bucket["data_sources_queried"] = avg
        return aggregates
