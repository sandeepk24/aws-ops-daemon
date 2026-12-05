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
    StorageOptimizationSettings,
    StorageSettings,
)
from aws_ops_daemon.di import ApplicationContainer
from aws_ops_daemon.inventory.models import InventoryResource, ResourceKind
from aws_ops_daemon.schemas.common import MissingDataState
from aws_ops_daemon.storage_opt.models import StorageOptimizationSnapshot
from aws_ops_daemon.storage_opt.repository import StorageOptimizationRepository
from aws_ops_daemon.storage_opt.service import StorageOptimizationService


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
        storage_optimization=StorageOptimizationSettings(
            discover_from_live_apis=False,
            prefer_s3_inventory=False,
            prefer_storage_lens=False,
            cloudwatch_metrics_enabled=False,
        ),
    )


def test_storage_latest_empty(tmp_path: Path) -> None:
    app = create_app(ApplicationContainer(config=_config(tmp_path)))
    client = TestClient(app)
    response = client.get("/storage/latest")
    assert response.status_code == 200
    assert "No storage optimization snapshots" in response.json()["message"]


def test_storage_latest_and_status_non_stub(tmp_path: Path) -> None:
    config = _config(tmp_path)
    repo = StorageOptimizationRepository(config.storage.sqlite_path)
    repo.initialize()
    repo.save_snapshot(
        StorageOptimizationSnapshot(
            snapshot_id="storage-1",
            state=MissingDataState.AVAILABLE,
            summary="ok",
            metrics={"ai_s3_resources": 2.0, "recommendation_count": 1.0},
        )
    )
    app = create_app(ApplicationContainer(config=config))
    client = TestClient(app)
    latest = client.get("/storage/latest").json()
    assert latest["snapshot_id"] == "storage-1"
    assert latest["metrics"]["ai_s3_resources"] == 2.0

    status = client.get("/status").json()
    lenses = {item["lens"]: item for item in status["lenses"]}
    storage = lenses["storage_optimization"]
    assert storage["collector_stub"] is False
    assert storage["analytics_stub"] is False
    assert storage["recommendation_stub"] is False


def test_service_offline_inventory_path(tmp_path: Path) -> None:
    config = _config(tmp_path)
    # Disable enabled accounts path by clearing accounts collection targets via empty live discovery.
    config = config.model_copy(
        update={
            "aws": config.aws.model_copy(
                update={
                    "accounts": [
                        config.aws.accounts[0].model_copy(update={"enabled": False})
                    ]
                }
            )
        }
    )
    service = StorageOptimizationService(config=config)
    resources = [
        InventoryResource(
            resource_id="s3_bucket:111:us-east-1:kb-docs",
            kind=ResourceKind.S3_BUCKET,
            name="kb-docs",
            account_id="111122223333",
            account_name="acct",
            region="us-east-1",
            service="s3",
            attributes={"linked_knowledge_base_id": "kb1"},
        )
    ]
    snapshot = service.analyze(persist=False, provided_resources=resources, provided_edges=[])
    assert snapshot.ai_s3_resources
    assert snapshot.metrics["source_document_downloads"] == 0.0
    assert "were not downloaded" in snapshot.summary
