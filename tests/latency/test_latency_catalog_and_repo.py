from pathlib import Path

from aws_ops_daemon.latency.api_catalog import assert_latency_operation_allowed, validate_latency_api_catalog
from aws_ops_daemon.latency.iam_policy import generate_latency_least_privilege_policy
from aws_ops_daemon.latency.models import LatencySnapshot
from aws_ops_daemon.latency.repository import LatencyRepository
from aws_ops_daemon.schemas.common import MissingDataState


def test_latency_api_catalog_validates_against_botocore() -> None:
    catalog = validate_latency_api_catalog()
    services = {entry.service for entry in catalog}
    assert "cloudwatch" in services
    assert "xray" in services
    assert_latency_operation_allowed("cloudwatch", "ListMetrics")
    assert_latency_operation_allowed("cloudwatch", "GetMetricData")


def test_latency_policy_contains_cloudwatch_reads() -> None:
    policy = generate_latency_least_privilege_policy()
    actions = policy["Statement"][0]["Action"]
    assert "cloudwatch:ListMetrics" in actions
    assert "cloudwatch:GetMetricData" in actions
    assert "xray:GetTraceSummaries" in actions


def test_latency_repository_round_trip(tmp_path: Path) -> None:
    repo = LatencyRepository(tmp_path / "latency.sqlite3")
    repo.initialize()
    snapshot = LatencySnapshot(
        snapshot_id="snap-1",
        state=MissingDataState.AVAILABLE,
        summary="test",
        metrics={"discovered_metrics": 3.0},
    )
    repo.save_snapshot(snapshot)
    loaded = repo.get_snapshot("snap-1")
    assert loaded is not None
    assert loaded.summary == "test"
    latest = repo.latest_summary()
    assert latest is not None
    assert latest["snapshot_id"] == "snap-1"

    from datetime import UTC, datetime

    wm = datetime(2026, 12, 5, tzinfo=UTC)
    repo.set_watermark("111122223333", "us-east-1", wm)
    assert repo.get_watermark("111122223333", "us-east-1") == wm
