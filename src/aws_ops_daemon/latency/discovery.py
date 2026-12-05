"""Discover CloudWatch metrics and dimensions for Bedrock / AgentCore / KB."""

from __future__ import annotations

import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import LatencySettings
from aws_ops_daemon.latency.api_catalog import assert_latency_operation_allowed
from aws_ops_daemon.latency.models import DiscoveredMetric
from aws_ops_daemon.latency.query_controls import QueryBudget
from aws_ops_daemon.latency.semantics import classify_metric_name, classify_namespace

LOGGER = logging.getLogger("aws_ops_daemon.latency.discovery")


class CloudWatchMetricDiscovery:
    """Discover which metrics/dimensions actually exist rather than assuming them."""

    def __init__(
        self,
        settings: LatencySettings,
        session_factory: AwsSessionFactory,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def discover_for_target(
        self,
        target: SessionTarget,
        budget: QueryBudget,
    ) -> list[DiscoveredMetric]:
        if not self._settings.cloudwatch_enabled:
            return []
        assert_latency_operation_allowed("cloudwatch", "ListMetrics")
        session = self._session_factory.create_target_session(target)
        client = session.client("cloudwatch", region_name=target.region)

        discovered: list[DiscoveredMetric] = []
        seen: set[str] = set()
        candidate_names = {name.lower() for name in self._settings.metric_name_candidates}

        for namespace in self._settings.preferred_namespaces:
            budget.namespaces_probed.append(namespace)
            try:
                page_metrics = self._list_metrics_for_namespace(client, namespace, budget)
            except Exception as exc:
                LOGGER.warning(
                    "ListMetrics failed for namespace=%s account=%s region=%s: %s",
                    namespace,
                    target.account.account_id,
                    target.region,
                    exc,
                )
                budget.notes.append(f"list_metrics_failed:{namespace}:{type(exc).__name__}")
                continue

            if not page_metrics:
                # Namespace may simply not exist in this account/region.
                budget.notes.append(f"namespace_empty_or_unavailable:{namespace}")
                continue

            for raw in page_metrics:
                metric_name = str(raw.get("MetricName") or "")
                if not metric_name:
                    continue
                # Prefer candidate names when configured, but keep other Bedrock-family
                # metrics that were discovered under preferred namespaces.
                if candidate_names and metric_name.lower() not in candidate_names:
                    # Still accept if it looks latency/token/error related.
                    semantic_probe = classify_metric_name(metric_name)
                    if semantic_probe.value == "other":
                        continue
                dimensions = {
                    str(dim.get("Name")): str(dim.get("Value"))
                    for dim in (raw.get("Dimensions") or [])
                    if dim.get("Name") is not None and dim.get("Value") is not None
                }
                metric = DiscoveredMetric(
                    namespace=str(raw.get("Namespace") or namespace),
                    namespace_family=classify_namespace(str(raw.get("Namespace") or namespace)),
                    metric_name=metric_name,
                    semantic=classify_metric_name(metric_name),
                    dimensions=dimensions,
                    account_id=target.account.account_id,
                    region=target.region,
                )
                key = _metric_identity_key(metric)
                if key in seen:
                    continue
                seen.add(key)
                discovered.append(metric)

        budget.metrics_discovered += len(discovered)
        return discovered

    def _list_metrics_for_namespace(
        self,
        client: Any,
        namespace: str,
        budget: QueryBudget,
    ) -> list[dict[str, Any]]:
        metrics: list[dict[str, Any]] = []
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Namespace": namespace}
            if token:
                kwargs["NextToken"] = token
            budget.list_metrics_calls += 1
            response = client.list_metrics(**kwargs)
            metrics.extend(response.get("Metrics") or [])
            token = response.get("NextToken")
            if not token:
                break
        return metrics


def _metric_identity_key(metric: DiscoveredMetric) -> str:
    dims = ",".join(f"{k}={v}" for k, v in sorted(metric.dimensions.items()))
    return (
        f"{metric.account_id}|{metric.region}|{metric.namespace}|"
        f"{metric.metric_name}|{dims}"
    )
