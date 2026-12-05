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
from aws_ops_daemon.prompts.models import PromptAnalyticsSnapshot
from aws_ops_daemon.prompts.repository import PromptAnalyticsRepository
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


def test_prompts_latest_empty(tmp_path: Path) -> None:
    app = create_app(ApplicationContainer(config=_config(tmp_path)))
    client = TestClient(app)
    response = client.get("/prompts/latest")
    assert response.status_code == 200
    assert "No prompt analytics snapshots" in response.json()["message"]


def test_prompts_latest_and_status_non_stub(tmp_path: Path) -> None:
    config = _config(tmp_path)
    repo = PromptAnalyticsRepository(config.storage.sqlite_path)
    repo.initialize()
    repo.save_snapshot(
        PromptAnalyticsSnapshot(
            snapshot_id="prompt-1",
            state=MissingDataState.AVAILABLE,
            summary="ok",
            metrics={"records_parsed": 3.0},
        )
    )
    app = create_app(ApplicationContainer(config=config))
    client = TestClient(app)
    latest = client.get("/prompts/latest").json()
    assert latest["snapshot_id"] == "prompt-1"
    assert latest["metrics"]["records_parsed"] == 3.0

    status = client.get("/status").json()
    lenses = {item["lens"]: item for item in status["lenses"]}
    prompt = lenses["prompt_analytics"]
    assert prompt["collector_stub"] is False
    assert prompt["analytics_stub"] is False
    assert prompt["recommendation_stub"] is False
