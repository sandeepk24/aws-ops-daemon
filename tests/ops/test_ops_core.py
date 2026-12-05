from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aws_ops_daemon.config.models import (
    AppConfig,
    AppSettings,
    AwsAccountConfig,
    AwsCollectionSettings,
    AwsSettings,
    FeatureFlags,
    OpsSettings,
    StorageSettings,
)
from aws_ops_daemon.ops.budgets import RunBudgetTracker
from aws_ops_daemon.ops.checkpoints import CheckpointStore
from aws_ops_daemon.ops.env import validate_environment
from aws_ops_daemon.ops.lock import SingleWriterLock
from aws_ops_daemon.ops.publisher import AtomicPublisher
from aws_ops_daemon.ops.sanitize import assert_no_static_credential_env, sanitize_text
from aws_ops_daemon.ops.schedule import is_due


def test_sanitize_redacts_access_key_patterns() -> None:
    text = "user AKIAIOSFODNN7EXAMPLE secret=abcd password=hunter2"
    redacted = sanitize_text(text)
    assert "AKIAIOSFODNN7EXAMPLE" not in redacted
    assert "[REDACTED" in redacted


def test_static_env_warnings_do_not_echo_values() -> None:
    warnings = assert_no_static_credential_env(
        {"AWS_ACCESS_KEY_ID": "AKIA...", "AWS_SECRET_ACCESS_KEY": "super-secret-value"}
    )
    assert warnings
    assert "super-secret-value" not in warnings[0]


def test_checkpoint_roundtrip(tmp_path: Path) -> None:
    store = CheckpointStore(tmp_path / "cp")
    store.mark_attempt("bedrock_finops", "111122223333", "us-east-1")
    store.mark_success(
        "bedrock_finops",
        "111122223333",
        "us-east-1",
        window_end=datetime.now(UTC),
        note="ok",
    )
    loaded = store.load("bedrock_finops", "111122223333", "us-east-1")
    assert loaded.last_status == "success"
    assert loaded.failure_count == 0


def test_frequency_due_logic() -> None:
    from aws_ops_daemon.ops.checkpoints import CollectionCheckpoint

    fresh = CollectionCheckpoint(
        lens="inventory",
        account_id="1",
        region="us-east-1",
        last_success_end=datetime.now(UTC) - timedelta(hours=1),
    )
    assert not is_due(fresh, min_hours=24)
    stale = CollectionCheckpoint(
        lens="inventory",
        account_id="1",
        region="us-east-1",
        last_success_end=datetime.now(UTC) - timedelta(hours=25),
    )
    assert is_due(stale, min_hours=24)


def test_budget_enforcement() -> None:
    config = AppConfig(
        app=AppSettings(name="aws-ops-daemon"),
        storage=StorageSettings(sqlite_path=Path("data/x.sqlite3")),
        aws=AwsSettings(
            default_region="us-east-1",
            accounts=[
                AwsAccountConfig(
                    name="a",
                    account_id="111122223333",
                    role_arn="arn:aws:iam::111122223333:role/r",
                    regions=["us-east-1"],
                    enabled=True,
                )
            ],
            collection=AwsCollectionSettings(),
        ),
        features=FeatureFlags(),
        ops=OpsSettings(),
    )
    tracker = RunBudgetTracker.from_config(config)
    tracker.consume_cost_explorer(config.ops.budgets.cost_explorer_max_requests_per_run)
    with pytest.raises(RuntimeError, match="Cost Explorer"):
        tracker.consume_cost_explorer(1)


def test_atomic_publisher(tmp_path: Path) -> None:
    pub = AtomicPublisher(tmp_path / "staging", tmp_path / "published")
    path = pub.publish_json("daily/test.json", {"hello": "world"})
    assert path.exists()
    assert "hello" in path.read_text()


def test_single_writer_lock(tmp_path: Path) -> None:
    lock_path = tmp_path / "locks" / "ai-lens.lock"
    with SingleWriterLock(lock_path, timeout_seconds=5, stale_seconds=60, purpose="test"):
        assert lock_path.exists()
        with pytest.raises(TimeoutError):
            SingleWriterLock(lock_path, timeout_seconds=1, stale_seconds=60).acquire()


def test_env_validation_flags_static_keys(tmp_path: Path) -> None:
    config = AppConfig(
        app=AppSettings(name="aws-ops-daemon"),
        storage=StorageSettings(sqlite_path=tmp_path / "db.sqlite3"),
        aws=AwsSettings(
            default_region="us-east-1",
            accounts=[
                AwsAccountConfig(
                    name="a",
                    account_id="111122223333",
                    role_arn="arn:aws:iam::111122223333:role/r",
                    regions=["us-east-1"],
                    enabled=True,
                )
            ],
        ),
        ops=OpsSettings(
            data_dir=tmp_path / "data",
            lock_path=tmp_path / "data/locks/ai-lens.lock",
            checkpoint_dir=tmp_path / "data/checkpoints",
            report_dir=tmp_path / "data/reports",
            staging_dir=tmp_path / "data/staging",
            published_dir=tmp_path / "data/published",
        ),
    )
    result = validate_environment(
        config, environ={"AWS_SECRET_ACCESS_KEY": "should-not-appear"}
    )
    assert result.warnings
    assert all("should-not-appear" not in w for w in result.warnings)


def test_example_config_includes_ops() -> None:
    from aws_ops_daemon.config import load_config

    config = load_config(Path("config.example.yaml"))
    assert config.ops.budgets.athena_max_queries_per_run == 20
    assert config.finops.max_cost_explorer_requests_per_run == 40
