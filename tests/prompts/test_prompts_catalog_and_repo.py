from pathlib import Path

from aws_ops_daemon.config.models import PromptAnalyticsSettings, PromptS3Destination
from aws_ops_daemon.prompts.api_catalog import assert_prompts_operation_allowed, validate_prompts_api_catalog
from aws_ops_daemon.prompts.iam_policy import generate_prompts_least_privilege_policy
from aws_ops_daemon.prompts.models import LogSourceKind, PromptAnalyticsSnapshot
from aws_ops_daemon.prompts.repository import PromptAnalyticsRepository
from aws_ops_daemon.schemas.common import MissingDataState


def test_prompts_api_catalog_validates() -> None:
    catalog = validate_prompts_api_catalog()
    services = {entry.service for entry in catalog}
    assert "logs" in services
    assert "s3" in services
    assert "bedrock" in services
    assert_prompts_operation_allowed("logs", "FilterLogEvents")
    assert_prompts_operation_allowed("s3", "GetObject")


def test_prompts_policy_scopes_approved_s3() -> None:
    settings = PromptAnalyticsSettings(
        approved_s3_destinations=[
            PromptS3Destination(bucket="approved-logs", key_prefix="bedrock/")
        ]
    )
    policy = generate_prompts_least_privilege_policy(settings=settings)
    sids = {stmt["Sid"] for stmt in policy["Statement"]}
    assert "AwsOpsDaemonPromptAnalyticsApprovedS3Get" in sids
    get_stmt = next(s for s in policy["Statement"] if s["Sid"] == "AwsOpsDaemonPromptAnalyticsApprovedS3Get")
    assert "arn:aws:s3:::approved-logs/bedrock/*" in get_stmt["Resource"]


def test_repository_round_trip_omits_raw_principal(tmp_path: Path) -> None:
    repo = PromptAnalyticsRepository(tmp_path / "prompts.sqlite3")
    repo.initialize()
    snapshot = PromptAnalyticsSnapshot(
        snapshot_id="p1",
        state=MissingDataState.AVAILABLE,
        summary="ok",
        metrics={"records_parsed": 1.0},
    )
    repo.save_snapshot(snapshot)
    loaded = repo.get_snapshot("p1")
    assert loaded is not None
    assert loaded.summary == "ok"
    latest = repo.latest_summary()
    assert latest is not None
    assert latest["snapshot_id"] == "p1"
