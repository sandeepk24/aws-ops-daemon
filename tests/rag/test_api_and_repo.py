from pathlib import Path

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
from aws_ops_daemon.rag.models import RagAnalyticsSnapshot
from aws_ops_daemon.rag.repository import RagAnalyticsRepository
from aws_ops_daemon.schemas.common import MissingDataState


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
    )


def test_rag_latest_empty(tmp_path: Path) -> None:
    app = create_app(ApplicationContainer(config=_config(tmp_path)))
    client = TestClient(app)
    response = client.get("/rag/latest")
    assert response.status_code == 200
    assert "No RAG analytics snapshots" in response.json()["message"]


def test_rag_latest_and_status_non_stub(tmp_path: Path) -> None:
    config = _config(tmp_path)
    repo = RagAnalyticsRepository(config.storage.sqlite_path)
    repo.initialize()
    repo.save_snapshot(
        RagAnalyticsSnapshot(
            snapshot_id="rag-1",
            state=MissingDataState.AVAILABLE,
            summary="ok",
            metrics={"knowledge_bases": 2.0, "recommendation_count": 1.0},
        )
    )
    app = create_app(ApplicationContainer(config=config))
    client = TestClient(app)
    latest = client.get("/rag/latest").json()
    assert latest["snapshot_id"] == "rag-1"
    assert latest["metrics"]["knowledge_bases"] == 2.0

    status = client.get("/status").json()
    lenses = {item["lens"]: item for item in status["lenses"]}
    rag = lenses["rag_optimization"]
    assert rag["collector_stub"] is False
    assert rag["analytics_stub"] is False
    assert rag["recommendation_stub"] is False
