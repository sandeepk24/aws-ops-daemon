from pathlib import Path

from fastapi.testclient import TestClient

from aws_ops_daemon.agentops.api_catalog import validate_agentops_api_catalog
from aws_ops_daemon.agentops.iam_policy import generate_agentops_least_privilege_policy
from aws_ops_daemon.agentops.models import AgentOpsSnapshot
from aws_ops_daemon.agentops.repository import AgentOpsRepository
from aws_ops_daemon.agentops.service import AgentOpsService
from aws_ops_daemon.api import create_app
from aws_ops_daemon.config.models import (
    AgentOpsSettings,
    ApiSettings,
    AppConfig,
    AppSettings,
    AwsAccountConfig,
    AwsCollectionSettings,
    AwsSettings,
    FeatureFlags,
    StorageSettings,
)
from aws_ops_daemon.di import ApplicationContainer
from aws_ops_daemon.schemas.common import MissingDataState
from tests.agentops.test_graph_and_analytics import _span
from aws_ops_daemon.agentops.models import SpanKind


def _config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        app=AppSettings(name="aws-ops-daemon"),
        storage=StorageSettings(sqlite_path=tmp_path / "test.sqlite3"),
        aws=AwsSettings(
            default_region="us-east-1",
            accounts=[
                AwsAccountConfig(
                    name="shared-services",
                    account_id="111122223333",
                    role_arn="arn:aws:iam::111122223333:role/aws-ops-daemon-readonly",
                    regions=["us-east-1"],
                    enabled=True,
                )
            ],
            collection=AwsCollectionSettings(),
        ),
        features=FeatureFlags(),
        api=ApiSettings(),
        agentops=AgentOpsSettings(
            xray_traces_enabled=False,
            cloudwatch_logs_enabled=False,
            agentcore_insights_enabled=False,
        ),
    )


def test_agentops_catalog_and_policy() -> None:
    catalog = validate_agentops_api_catalog()
    ops = {(e.service, e.operation) for e in catalog}
    assert ("xray", "BatchGetTraces") in ops
    assert ("bedrock-agentcore", "ListAgentInsights") in ops
    policy = generate_agentops_least_privilege_policy()
    deny = next(s for s in policy["Statement"] if s["Sid"] == "AwsOpsDaemonAgentOpsDenyMutations")
    assert "bedrock-agentcore:InvokeAgentRuntime" in deny["Action"]
    assert Path("policies/aws-ops-daemon-agentops-readonly.json").exists()


def test_agentops_latest_and_status(tmp_path: Path) -> None:
    config = _config(tmp_path)
    repo = AgentOpsRepository(config.storage.sqlite_path)
    repo.initialize()
    repo.save_snapshot(
        AgentOpsSnapshot(
            snapshot_id="a1",
            state=MissingDataState.AVAILABLE,
            summary="ok",
            metrics={"traces_observed": 2.0, "fabricated_steps": 0.0},
        )
    )
    app = create_app(ApplicationContainer(config=config))
    client = TestClient(app)
    latest = client.get("/agentops/latest").json()
    assert latest["snapshot_id"] == "a1"
    status = client.get("/status").json()
    lens = {item["lens"]: item for item in status["lenses"]}["agentops"]
    assert lens["collector_stub"] is False
    assert lens["analytics_stub"] is False
    assert lens["recommendation_stub"] is False


def test_service_with_provided_spans_marks_no_fabrications(tmp_path: Path) -> None:
    config = _config(tmp_path)
    service = AgentOpsService(config=config)
    spans = [
        _span("root", name="agent", kind=SpanKind.AGENT),
        _span("child", parent="missing", name="tool", kind=SpanKind.TOOL, start_offset_ms=5),
    ]
    snapshot = service.analyze(persist=False, provided_spans=spans, provided_insights=[])
    assert snapshot.coverage.fabricated_steps == 0
    assert snapshot.coverage.incomplete_traces >= 1
    assert "were not fabricated" in snapshot.summary
