from pathlib import Path

from fastapi.testclient import TestClient

from aws_ops_daemon.api import create_app
from aws_ops_daemon.config.models import (
    ApiSettings,
    AppConfig,
    AppSettings,
    AwsAccountConfig,
    AwsSettings,
    FeatureFlags,
    StorageSettings,
)
from aws_ops_daemon.di import ApplicationContainer


def test_inventory_latest_empty(tmp_path: Path) -> None:
    config = AppConfig(
        app=AppSettings(name="aws-ops-daemon"),
        storage=StorageSettings(sqlite_path=tmp_path / "db.sqlite3"),
        aws=AwsSettings(
            default_region="us-east-1",
            accounts=[
                AwsAccountConfig(
                    name="shared",
                    account_id="111122223333",
                    role_arn="arn:aws:iam::111122223333:role/aws-ops-daemon-readonly",
                    regions=["us-east-1"],
                )
            ],
        ),
        features=FeatureFlags(),
        api=ApiSettings(),
    )
    client = TestClient(create_app(ApplicationContainer(config=config)))
    response = client.get("/inventory/latest")
    assert response.status_code == 200
    assert "No inventory snapshots" in response.json()["message"]
