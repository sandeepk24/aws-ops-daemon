from pathlib import Path

from typer.testing import CliRunner

from aws_ops_daemon.cli.ai_lens import app
from aws_ops_daemon.config import load_config
from aws_ops_daemon.config.models import (
    AppConfig,
    AppSettings,
    AwsAccountConfig,
    AwsSettings,
    FeatureFlags,
    OpsSettings,
    RecommendationEngineSettings,
    StorageSettings,
)
from aws_ops_daemon.di import ApplicationContainer
from aws_ops_daemon.ops.orchestrator import OpsOrchestrator
from aws_ops_daemon.ops.reports import generate_weekly_optimization_report


def _config(tmp_path: Path) -> AppConfig:
    return AppConfig(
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
        features=FeatureFlags(),
        recommendation_engine=RecommendationEngineSettings(),
        ops=OpsSettings(
            data_dir=tmp_path / "data",
            lock_path=tmp_path / "data/locks/ai-lens.lock",
            checkpoint_dir=tmp_path / "data/checkpoints",
            report_dir=tmp_path / "data/reports",
            staging_dir=tmp_path / "data/staging",
            published_dir=tmp_path / "data/published",
        ),
    )


def test_weekly_report_never_claims_guaranteed(tmp_path: Path) -> None:
    config = _config(tmp_path)
    report = generate_weekly_optimization_report(config)
    assert report["report_type"] == "weekly_optimization"
    assert Path(report["published_json"]).exists()
    assert all(not f["savings_guaranteed"] for f in report["findings"])
    body = Path(report["published_markdown"]).read_text()
    assert "Findings" in body


def test_ai_lens_validate_help() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in (
        "validate",
        "discover",
        "collect",
        "analyze",
        "recommend",
        "report",
        "serve",
        "doctor",
    ):
        assert command in result.stdout


def test_collect_dry_run(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(Path("config.example.yaml").read_text())
    config = load_config(config_path)
    config.ops.data_dir = tmp_path / "data"
    config.ops.lock_path = tmp_path / "data/locks/ai-lens.lock"
    config.ops.checkpoint_dir = tmp_path / "data/checkpoints"
    config.ops.report_dir = tmp_path / "data/reports"
    config.ops.staging_dir = tmp_path / "data/staging"
    config.ops.published_dir = tmp_path / "data/published"
    config.storage.sqlite_path = tmp_path / "db.sqlite3"
    container = ApplicationContainer(config=config)
    container.configure()
    result = OpsOrchestrator(container).collect(force=True, dry_run=True)
    assert result.results
    assert all(r.status in {"dry_run", "skipped"} for r in result.results)
