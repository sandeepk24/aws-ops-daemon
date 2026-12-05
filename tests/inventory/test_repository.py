from datetime import UTC, datetime

from aws_ops_daemon.inventory.models import (
    DependencyEdge,
    InventoryResource,
    InventorySnapshot,
    RelationshipConfidence,
    RelationshipType,
    ResourceKind,
    TargetDiscoveryResult,
)
from aws_ops_daemon.inventory.repository import InventoryRepository
from aws_ops_daemon.schemas.common import MissingDataState


def test_inventory_repository_persists_snapshot(tmp_path) -> None:
    db_path = tmp_path / "inventory.sqlite3"
    repository = InventoryRepository(db_path)
    repository.initialize()

    resource = InventoryResource(
        resource_id="foundation_model:111122223333:us-east-1:model-1",
        kind=ResourceKind.FOUNDATION_MODEL,
        account_id="111122223333",
        account_name="shared",
        region="us-east-1",
        service="bedrock",
        name="model-1",
    )
    edge = DependencyEdge(
        edge_id="edge:1",
        source_resource_id=resource.resource_id,
        target_resource_id="application:checkout",
        relationship_type=RelationshipType.OWNED_BY_APPLICATION,
        confidence=RelationshipConfidence.INFERRED,
        evidence="tag",
    )
    snapshot = InventorySnapshot(
        snapshot_id="snap-1",
        created_at=datetime.now(UTC),
        state=MissingDataState.PARTIAL,
        targets=[
            TargetDiscoveryResult(
                account_id="111122223333",
                account_name="shared",
                region="us-east-1",
                state=MissingDataState.AVAILABLE,
                resources=[resource],
                errors=[],
                started_at=datetime.now(UTC),
                finished_at=datetime.now(UTC),
            )
        ],
        resources=[resource],
        edges=[edge],
        errors=[],
        summary={"foundation_model": 1},
    )

    repository.save_snapshot(snapshot)
    latest = repository.latest_snapshot_summary()
    assert latest is not None
    assert latest["snapshot_id"] == "snap-1"
    assert repository.list_resources("snap-1")[0].name == "model-1"
    assert repository.list_edges("snap-1")[0].confidence == RelationshipConfidence.INFERRED
