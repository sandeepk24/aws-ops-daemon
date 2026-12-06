from pathlib import Path

from aws_ops_daemon.config.models import PromptAnalyticsSettings
from aws_ops_daemon.db.sqlite_util import connect_sqlite
from aws_ops_daemon.prompts.analytics import analyze_invocation_records
from aws_ops_daemon.prompts.fingerprint import HmacFingerprinter
from aws_ops_daemon.prompts.models import LogSourceKind
from aws_ops_daemon.prompts.parsing import parse_invocation_log_event
from aws_ops_daemon.prompts.repository import PromptAnalyticsRepository
from aws_ops_daemon.prompts.service import PromptAnalyticsService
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
from aws_ops_daemon.prompts.sql import PROMPT_SQL_QUERIES, execute_allowlisted_query
from aws_ops_daemon.schemas.common import MissingDataState
from tests.prompts.synthetic import converse_event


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


def _records(settings: PromptAnalyticsSettings):
    fp = HmacFingerprinter(key=b"analytics-test-key", prefix_chars=128)
    events = [
        converse_event(
            request_id="r1",
            user_text="Static prefix shared content A",
            system="You are helpful. " * 600,
            input_tokens=5000,
            output_tokens=5000,
            tools=[{"toolSpec": {"name": f"t{i}"}} for i in range(25)],
            history=[{"role": "assistant", "content": [{"text": "ok"}]} for _ in range(45)],
        ),
        converse_event(
            request_id="r2",
            user_text="Static prefix shared content B",
            system="You are helpful. " * 600,
            input_tokens=4000,
            output_tokens=4500,
            principal_arn="arn:aws:sts::111122223333:assumed-role/AppRole/session-bob",
        ),
        converse_event(
            request_id="r3",
            user_text="Static prefix shared content A",
            system="You are helpful. " * 600,
            input_tokens=5000,
            output_tokens=5000,
            application="billing",
        ),
    ]
    # Exact duplicate of r1 body/response for duplicate detection
    events.append(
        converse_event(
            request_id="r4",
            user_text="Static prefix shared content A",
            system="You are helpful. " * 600,
            input_tokens=5000,
            output_tokens=5000,
        )
    )
    return [
        parse_invocation_log_event(
            event,
            settings=settings,
            fingerprinter=fp,
            source_kind=LogSourceKind.SYNTHETIC,
            estimated_usd=1.25 if i < 2 else None,
            estimated_usd_status=MissingDataState.AVAILABLE if i < 2 else MissingDataState.MISSING,
        )
        for i, event in enumerate(events)
    ]


def test_analytics_findings_from_synthetic_records() -> None:
    settings = PromptAnalyticsSettings(
        expensive_prompt_top_n=10,
        duplicate_similarity_min_count=2,
        excessive_output_tokens_threshold=4000,
        excessive_tool_definitions_threshold=20,
        system_prompt_growth_chars_threshold=1000,
        history_message_count_threshold=40,
    )
    records = _records(settings)
    result = analyze_invocation_records(records, settings)
    assert len(result["expensive_prompts"]) >= 1
    assert len(result["expensive_users"]) >= 1
    assert len(result["expensive_applications"]) >= 1
    assert any(s.subject_kind == "principal_fingerprint" for s in result["top_spenders"])
    assert any(
        s.identity_inference.startswith("shared_role_only")
        for s in result["top_spenders"]
        if s.subject_kind == "principal_fingerprint"
    )
    assert any(g.growth_type == "system_prompt_size" for g in result["growth_findings"])
    assert any(d.fingerprint_kind == "prefix" for d in result["duplicates"])
    assert any(b.bloat_type == "tools" for b in result["context_bloat"])
    assert any(b.bloat_type == "output" for b in result["context_bloat"])
    assert result["optimization_recommendations"]
    assert result["correlations"]
    coverage = result["coverage"]
    assert coverage.records_parsed == 4
    assert coverage.unattributed_estimated_cost_records >= 1


def test_service_with_synthetic_records_and_sql(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AWS_OPS_DAEMON_PROMPT_HMAC_KEY", "unit-test-hmac-key")
    config = _config(tmp_path)
    settings = config.prompts
    records = _records(settings)
    service = PromptAnalyticsService(config=config)
    snapshot = service.analyze(persist=True, synthetic_records=records)
    assert snapshot.state == MissingDataState.AVAILABLE
    assert all(r.principal_arn is None for r in snapshot.records)
    assert all(r.raw_content_persisted is False for r in snapshot.records)
    assert snapshot.expensive_users
    assert snapshot.expensive_applications
    assert snapshot.optimization_recommendations
    assert snapshot.labels.get("identity_policy") == "no_shared_role_user_inference"

    PromptAnalyticsRepository(config.storage.sqlite_path)
    # Ensure allowlisted SQL executes against the persisted redacted table.
    with connect_sqlite(config.storage.sqlite_path) as connection:
        for query in PROMPT_SQL_QUERIES:
            params: dict[str, object] = {
                "top_n": 10,
                "min_count": 2,
                "tool_threshold": 20,
                "tool_result_threshold": 1000,
                "output_threshold": 4000,
                "rag_threshold": 1000,
            }
            used = {k: v for k, v in params.items() if f":{k}" in query.sql}
            rows = execute_allowlisted_query(connection, name=query.name, params=used)
            assert isinstance(rows, list)
        coverage_rows = execute_allowlisted_query(connection, name="coverage_gaps")
        assert coverage_rows[0][0] == 4
