"""Regression tests for follow-up findings from the deep security audit."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from aws_ops_daemon.config.models import (
    AppConfig,
    AppSettings,
    AwsAccountConfig,
    AwsCollectionSettings,
    AwsSettings,
    CurAthenaSettings,
    DeploymentEnvironment,
    FeatureFlags,
    PromptAnalyticsSettings,
    StorageSettings,
)
from aws_ops_daemon.db.sqlite_util import connect_sqlite
from aws_ops_daemon.ops.env import validate_environment
from aws_ops_daemon.prompts.fingerprint import HmacFingerprinter
from aws_ops_daemon.prompts.models import (
    CoverageReport,
    InvocationOperation,
    LogSourceKind,
    NormalizedInvocationRecord,
    PrincipalKind,
    PromptAnalyticsSnapshot,
    UntrustedContentPolicy,
)
from aws_ops_daemon.prompts.repository import PromptAnalyticsRepository
from aws_ops_daemon.schemas.common import MissingDataState


def test_hmac_from_settings_refuses_predictable_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AWS_OPS_DAEMON_PROMPT_HMAC_KEY", raising=False)
    with pytest.raises(ValueError, match="Missing HMAC key"):
        HmacFingerprinter.from_settings(PromptAnalyticsSettings())


def test_hmac_insecure_fallback_requires_explicit_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AWS_OPS_DAEMON_PROMPT_HMAC_KEY", raising=False)
    fp = HmacFingerprinter.from_settings(
        PromptAnalyticsSettings(allow_insecure_hmac_fallback=True)
    )
    assert fp.key.startswith(b"insecure-dev-fallback:")


def test_cur_athena_rejects_sql_metacharacters_in_identifiers() -> None:
    with pytest.raises(ValidationError):
        CurAthenaSettings(
            enabled=True,
            workgroup="wg",
            database="db;drop",
            table="cur",
            output_s3_uri="s3://bucket/out/",
        )


def test_save_snapshot_drops_raw_rows_without_redacted_preview(tmp_path: Path) -> None:
    db = tmp_path / "prompts.sqlite3"
    repo = PromptAnalyticsRepository(db)
    repo.initialize()
    bad = NormalizedInvocationRecord(
        record_id="bad",
        request_id="r-bad",
        model_id="model",
        operation=InvocationOperation.CONVERSE,
        timestamp=datetime.now(UTC),
        account_id="111122223333",
        region="us-east-1",
        principal_fingerprint="fp",
        principal_kind=PrincipalKind.UNKNOWN,
        source_kind=LogSourceKind.SYNTHETIC,
        content_policy=UntrustedContentPolicy.REDACTED_ONLY,
        redacted_preview=None,
        raw_content_persisted=True,
    )
    good = bad.model_copy(
        update={
            "record_id": "good",
            "request_id": "r-good",
            "raw_content_persisted": False,
        }
    )
    snapshot = PromptAnalyticsSnapshot(
        snapshot_id="snap-1",
        created_at=datetime.now(UTC),
        state=MissingDataState.AVAILABLE,
        summary="test",
        records=[bad, good],
        coverage=CoverageReport(records_parsed=2),
    )
    repo.save_snapshot(snapshot)
    with connect_sqlite(db) as conn:
        rows = conn.execute(
            "SELECT record_id FROM prompt_invocation_records ORDER BY record_id"
        ).fetchall()
        payload = conn.execute(
            "SELECT payload_json FROM prompt_snapshots WHERE snapshot_id = ?",
            ("snap-1",),
        ).fetchone()[0]
    assert [r[0] for r in rows] == ["good"]
    assert "r-bad" not in payload


def test_production_env_requires_auth_and_hmac(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("AWS_OPS_DAEMON_PROMPT_HMAC_KEY", raising=False)
    config = AppConfig(
        app=AppSettings(name="aws-ops-daemon", env=DeploymentEnvironment.PRODUCTION),
        storage=StorageSettings(sqlite_path=tmp_path / "db.sqlite3"),
        aws=AwsSettings(
            default_region="us-east-1",
            accounts=[
                AwsAccountConfig(
                    name="shared-services",
                    account_id="111122223333",
                    role_arn="arn:aws:iam::111122223333:role/aws-ops-daemon-readonly",
                    regions=["us-east-1"],
                    enabled=True,
                    external_id="ext-1",
                )
            ],
            collection=AwsCollectionSettings(),
        ),
        features=FeatureFlags(prompt_analytics=True),
    )
    result = validate_environment(config, environ={})
    assert result.ok is False
    assert any("auth_enabled" in e for e in result.errors)
    assert any("PROMPT_HMAC" in e for e in result.errors)
