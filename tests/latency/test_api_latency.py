from fastapi.testclient import TestClient

from aws_ops_daemon.api import create_app
from aws_ops_daemon.config.models import (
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
from aws_ops_daemon.latency.models import LatencySnapshot
from aws_ops_daemon.latency.repository import LatencyRepository
from aws_ops_daemon.schemas.common import MissingDataState


def build_config(tmp_path) -> AppConfig:  # noqa: ANN001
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
    )


def test_latency_latest_empty(tmp_path) -> None:  # noqa: ANN001
    app = create_app(ApplicationContainer(config=build_config(tmp_path)))
    client = TestClient(app)
    response = client.get("/latency/latest")
    assert response.status_code == 200
    assert "No latency snapshots" in response.json()["message"]


def test_latency_latest_with_snapshot(tmp_path) -> None:  # noqa: ANN001
    config = build_config(tmp_path)
    repo = LatencyRepository(config.storage.sqlite_path)
    repo.initialize()
    repo.save_snapshot(
        LatencySnapshot(
            snapshot_id="lat-1",
            state=MissingDataState.AVAILABLE,
            summary="ok",
            metrics={"bottleneck_findings": 2.0},
        )
    )
    app = create_app(ApplicationContainer(config=config))
    client = TestClient(app)
    response = client.get("/latency/latest")
    assert response.status_code == 200
    body = response.json()
    assert body["snapshot_id"] == "lat-1"
    assert body["metrics"]["bottleneck_findings"] == 2.0


def test_status_marks_latency_as_non_stub(tmp_path) -> None:  # noqa: ANN001
    app = create_app(ApplicationContainer(config=build_config(tmp_path)))
    client = TestClient(app)
    response = client.get("/status")
    assert response.status_code == 200
    lenses = {item["lens"]: item for item in response.json()["lenses"]}
    latency = lenses["latency_analysis"]
    assert latency["collector_stub"] is False
    assert latency["analytics_stub"] is False
    assert latency["recommendation_stub"] is False
