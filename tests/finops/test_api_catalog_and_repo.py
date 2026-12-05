from datetime import UTC, datetime

from aws_ops_daemon.finops.api_catalog import validate_finops_api_catalog
from aws_ops_daemon.finops.iam_policy import generate_finops_least_privilege_policy
from aws_ops_daemon.finops.models import FinOpsSnapshot
from aws_ops_daemon.finops.repository import FinOpsRepository
from aws_ops_daemon.schemas.common import MissingDataState


def test_finops_catalog_validates() -> None:
    catalog = validate_finops_api_catalog()
    assert any(entry.service == "ce" and entry.operation == "GetCostAndUsage" for entry in catalog)
    assert any(entry.service == "pricing" and entry.operation == "GetProducts" for entry in catalog)
    policy = generate_finops_least_privilege_policy()
    assert "ce:GetCostAndUsage" in policy["Statement"][0]["Action"]


def test_finops_repository_roundtrip(tmp_path) -> None:
    repo = FinOpsRepository(tmp_path / "db.sqlite3")
    repo.initialize()
    snapshot = FinOpsSnapshot(
        snapshot_id="snap-finops-1",
        created_at=datetime.now(UTC),
        state=MissingDataState.PARTIAL,
        summary="test",
        metrics={"actual_total_usd": 1.25},
        dedup_report={"input_rows": 1},
    )
    repo.save_snapshot(snapshot)
    latest = repo.latest_summary()
    assert latest is not None
    assert latest["snapshot_id"] == "snap-finops-1"
    loaded = repo.get_snapshot("snap-finops-1")
    assert loaded is not None
    assert loaded.metrics["actual_total_usd"] == 1.25
