from datetime import UTC, datetime, timedelta
from typing import Any

from aws_ops_daemon.config.models import AwsAccountConfig, LatencySettings
from aws_ops_daemon.aws.session import SessionTarget
from aws_ops_daemon.latency.discovery import CloudWatchMetricDiscovery
from aws_ops_daemon.latency.query_controls import QueryBudget, resolve_collection_window
from aws_ops_daemon.latency.semantics import classify_metric_name, classify_namespace


class _FakeSessionFactory:
    def __init__(self, client: Any) -> None:
        self._client = client

    def create_target_session(self, target: SessionTarget):  # noqa: ANN201
        return self

    def client(self, service: str, region_name: str | None = None):  # noqa: ANN201
        assert service == "cloudwatch"
        return self._client


class _FakeCloudWatch:
    def __init__(self, pages: list[dict[str, Any]]) -> None:
        self._pages = pages
        self.calls = 0

    def list_metrics(self, **kwargs):  # noqa: ANN003
        self.calls += 1
        idx = self.calls - 1
        if idx >= len(self._pages):
            return {"Metrics": []}
        return self._pages[idx]


def test_resolve_collection_window_clamps_and_incremental() -> None:
    settings = LatencySettings(max_query_window_hours=24, incremental=True)
    now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    start, end, incremental = resolve_collection_window(
        settings,
        lookback_hours=72,
        now=now,
    )
    assert end == now
    assert end - start == timedelta(hours=24)
    assert incremental is False

    watermark = now - timedelta(hours=2)
    start2, end2, incremental2 = resolve_collection_window(
        settings,
        lookback_hours=72,
        now=now,
        watermark=watermark,
    )
    assert incremental2 is True
    assert start2 == watermark - timedelta(minutes=5)
    assert end2 == now


def test_discovery_uses_list_metrics_not_assumptions() -> None:
    pages = [
        {
            "Metrics": [
                {
                    "Namespace": "AWS/Bedrock",
                    "MetricName": "InvocationLatency",
                    "Dimensions": [{"Name": "ModelId", "Value": "m1"}],
                },
                {
                    "Namespace": "AWS/Bedrock",
                    "MetricName": "UnrelatedCustomMetric",
                    "Dimensions": [],
                },
            ]
        },
        {"Metrics": []},  # AgentCore empty
        {"Metrics": []},
        {
            "Metrics": [
                {
                    "Namespace": "AWS/Bedrock/KnowledgeBases",
                    "MetricName": "RetrievalLatency",
                    "Dimensions": [{"Name": "KnowledgeBaseId", "Value": "kb1"}],
                }
            ]
        },
        {"Metrics": []},
    ]
    # preferred_namespaces has 5 entries; provide enough pages
    while len(pages) < 5:
        pages.append({"Metrics": []})

    client = _FakeCloudWatch(pages)
    settings = LatencySettings(
        preferred_namespaces=[
            "AWS/Bedrock",
            "AWS/Bedrock/AgentCore",
            "AWS/BedrockAgentCore",
            "AWS/Bedrock/KnowledgeBases",
            "AWS/Bedrock/KnowledgeBase",
        ]
    )
    discovery = CloudWatchMetricDiscovery(settings, _FakeSessionFactory(client))  # type: ignore[arg-type]
    account = AwsAccountConfig(
        name="shared",
        account_id="111122223333",
        role_arn="arn:aws:iam::111122223333:role/aws-ops-daemon-readonly",
        regions=["us-east-1"],
    )
    target = SessionTarget(account=account, region="us-east-1")
    now = datetime.now(UTC)
    budget = QueryBudget(settings=settings, window_start=now - timedelta(hours=1), window_end=now, incremental=False)
    discovered = discovery.discover_for_target(target, budget)
    names = {m.metric_name for m in discovered}
    assert "InvocationLatency" in names
    assert "RetrievalLatency" in names
    assert "UnrelatedCustomMetric" not in names
    assert classify_namespace("AWS/Bedrock/AgentCore").value == "agentcore"
    assert classify_metric_name("CacheReadInputTokenCount").value == "cache_read_tokens"
