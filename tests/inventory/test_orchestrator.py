from datetime import UTC, datetime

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
from aws_ops_daemon.inventory.models import (
    InventoryResource,
    ResourceKind,
    TargetDiscoveryResult,
)
from aws_ops_daemon.inventory.orchestrator import InventoryDiscoveryService
from aws_ops_daemon.schemas.common import MissingDataState


def _config(tmp_path) -> AppConfig:
    return AppConfig(
        app=AppSettings(name="aws-ops-daemon", read_only=True, allow_llm_invocations=False),
        storage=StorageSettings(sqlite_path=tmp_path / "data.sqlite3"),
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
            collection=AwsCollectionSettings(max_parallel_accounts=1, max_parallel_regions=1),
        ),
        features=FeatureFlags(),
        api=ApiSettings(),
    )


def test_discover_persists_partial_snapshot(monkeypatch, tmp_path) -> None:
    config = _config(tmp_path)

    def fake_discover(session_holder):
        target = session_holder.target
        return TargetDiscoveryResult(
            account_id=target.account.account_id,
            account_name=target.account.name,
            region=target.region,
            state=MissingDataState.AVAILABLE,
            resources=[
                InventoryResource(
                    resource_id="bedrock_agent:111122223333:us-east-1:a1",
                    kind=ResourceKind.BEDROCK_AGENT,
                    account_id=target.account.account_id,
                    account_name=target.account.name,
                    region=target.region,
                    service="bedrock-agent",
                    name="agent-a",
                    tags={"Application": "payments"},
                    attributes={"foundation_model": "anthropic.claude-v2", "agent_id": "a1"},
                )
            ],
            errors=[],
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )

    monkeypatch.setattr(
        "aws_ops_daemon.inventory.orchestrator.discover_region_inventory",
        fake_discover,
    )
    monkeypatch.setattr(
        "aws_ops_daemon.inventory.orchestrator.validate_inventory_api_catalog",
        lambda: (),
    )

    service = InventoryDiscoveryService(config=config)
    snapshot = service.discover(persist=True)

    assert snapshot.resources
    assert snapshot.state in {MissingDataState.AVAILABLE, MissingDataState.PARTIAL}
    assert any(resource.kind == ResourceKind.APPLICATION for resource in snapshot.resources)
    latest = service._repository.latest_snapshot_summary()
    assert latest is not None
    assert latest["snapshot_id"] == snapshot.snapshot_id
