"""ai-lens CLI for production validate/discover/collect/analyze/recommend/report/serve/doctor."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Optional

import typer
import uvicorn

from aws_ops_daemon.analytics import build_analytics_registry
from aws_ops_daemon.analytics.base import AnalyticsRequest
from aws_ops_daemon.api import create_app
from aws_ops_daemon.cli.main import _build_container, _initialize_database
from aws_ops_daemon.config import load_config
from aws_ops_daemon.db import SqliteRepository
from aws_ops_daemon.inventory.orchestrator import InventoryDiscoveryService
from aws_ops_daemon.ops.doctor import run_doctor
from aws_ops_daemon.ops.env import validate_environment
from aws_ops_daemon.ops.orchestrator import OpsOrchestrator
from aws_ops_daemon.ops.reports import (
    generate_daily_anomaly_report,
    generate_weekly_optimization_report,
)
from aws_ops_daemon.ops.schedule import ALL_LENSES
from aws_ops_daemon.recommendations.engine.context import build_context
from aws_ops_daemon.recommendations.engine.service import RecommendationEngineService
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState

app = typer.Typer(
    name="ai-lens",
    help="AWS AI Lens production CLI for the Linux build server.",
    no_args_is_help=True,
)
ConfigPathOption = Annotated[
    Path, typer.Option("--config", exists=True, file_okay=True, dir_okay=False)
]


@app.command("validate")
def validate(config_path: ConfigPathOption = Path("config.yaml")) -> None:
    """Validate config and environment (no static credentials allowed)."""
    config = load_config(config_path)
    env = validate_environment(config)
    typer.echo(
        f"config ok: app={config.app.name} accounts={len(config.aws.accounts)} "
        f"read_only={config.app.read_only} demo_mode={config.api.demo_mode}"
    )
    for warning in env.warnings:
        typer.echo(f"warning: {warning}")
    for note in env.notes:
        typer.echo(f"note: {note}")
    for error in env.errors:
        typer.echo(f"error: {error}")
    if not env.ok:
        raise typer.Exit(code=1)
    typer.echo("environment validation passed")


@app.command("discover")
def discover(
    config_path: ConfigPathOption = Path("config.yaml"),
    persist: bool = typer.Option(True, "--persist/--no-persist"),
) -> None:
    """Run read-only inventory discovery across enabled accounts/regions."""
    container = _build_container(config_path)
    _initialize_database(container.config)
    service = InventoryDiscoveryService(
        config=container.config, session_factory=container.session_factory
    )
    snapshot = service.discover(persist=persist)
    typer.echo(
        f"inventory snapshot={snapshot.snapshot_id} state={snapshot.state.value} "
        f"resources={len(snapshot.resources)} edges={len(snapshot.edges)}"
    )


@app.command("collect")
def collect(
    config_path: ConfigPathOption = Path("config.yaml"),
    lens: Optional[str] = typer.Option(
        None, "--lens", help="Single lens or omit for all due lenses"
    ),
    force: bool = typer.Option(False, "--force", help="Ignore frequency gates"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Acquire lock and update checkpoints only"),
) -> None:
    """Collect due lenses under a single-writer lock with checkpoints and budgets."""
    container = _build_container(config_path)
    _initialize_database(container.config)
    lenses = None if lens in (None, "all") else [lens]
    if lenses:
        unknown = [item for item in lenses if item not in ALL_LENSES]
        if unknown:
            raise typer.BadParameter(f"unknown lens: {unknown}; choose from {ALL_LENSES}")
    orchestrator = OpsOrchestrator(container)
    result = orchestrator.collect(lenses=lenses, force=force, dry_run=dry_run)
    typer.echo(
        f"collect finished results={len(result.results)} budget={result.budget}"
    )
    for item in result.results:
        typer.echo(
            f"- {item.lens}: {item.status}"
            + (f" ({item.detail})" if item.detail else "")
        )
    if any(item.status == "failed" for item in result.results):
        raise typer.Exit(code=2)


@app.command("analyze")
def analyze(
    config_path: ConfigPathOption = Path("config.yaml"),
    lens: str = typer.Option("bedrock_finops", "--lens"),
) -> None:
    """Run analytics for a lens (uses persisted snapshots / collectors as implemented)."""
    container = _build_container(config_path)
    registry = build_analytics_registry(container.config)
    engine = registry.get(lens)
    if engine is None:
        raise typer.BadParameter(f"unknown lens: {lens}")
    result = engine.analyze(
        AnalyticsRequest(
            lens=lens,
            dataset=MissingDataEnvelope(state=MissingDataState.AVAILABLE, reason="ai-lens analyze"),
            metadata={},
        )
    )
    typer.echo(
        f"analyze lens={lens} state={result.data_state.state.value} summary={result.summary}"
    )


@app.command("recommend")
def recommend(
    config_path: ConfigPathOption = Path("config.yaml"),
    metrics_json: Optional[Path] = typer.Option(None, "--metrics-json"),
) -> None:
    """Evaluate deterministic recommendations (projected savings only)."""
    container = _build_container(config_path)
    metrics: dict[str, float] = {}
    if metrics_json is not None:
        payload = json.loads(metrics_json.read_text())
        raw = payload.get("metrics", payload) if isinstance(payload, dict) else {}
        for key, value in raw.items():
            if isinstance(value, (int, float)):
                metrics[str(key)] = float(value)
    else:
        # Prefer FinOps snapshot metrics when present.
        from aws_ops_daemon.finops.repository import FinOpsRepository

        repo = FinOpsRepository(container.config.storage.sqlite_path)
        repo.initialize()
        summary = repo.latest_summary()
        if summary and isinstance(summary.get("metrics"), dict):
            for key, value in summary["metrics"].items():
                if isinstance(value, (int, float)):
                    metrics[str(key)] = float(value)
    service = RecommendationEngineService(settings=container.config.recommendation_engine)
    report = service.evaluate(build_context(metrics=metrics))
    typer.echo(
        f"recommend findings={len(report.findings)} "
        f"allocated_savings_usd={report.total_allocated_savings_usd} "
        f"guaranteed=false auto_applied=false"
    )


@app.command("report")
def report(
    config_path: ConfigPathOption = Path("config.yaml"),
    report_type: str = typer.Option(
        "daily-anomaly",
        "--type",
        help="daily-anomaly | weekly-optimization",
    ),
) -> None:
    """Generate daily anomaly or weekly optimization reports (atomic publish)."""
    container = _build_container(config_path)
    SqliteRepository(database_path=container.config.storage.sqlite_path).initialize()
    if report_type in {"daily-anomaly", "daily_anomaly", "anomaly"}:
        payload = generate_daily_anomaly_report(container.config)
    elif report_type in {"weekly-optimization", "weekly_optimization", "optimization"}:
        payload = generate_weekly_optimization_report(container.config)
    else:
        raise typer.BadParameter("type must be daily-anomaly or weekly-optimization")
    typer.echo(
        f"report type={payload['report_type']} "
        f"json={payload.get('published_json')} md={payload.get('published_markdown')}"
    )


@app.command("serve")
def serve(config_path: ConfigPathOption = Path("config.yaml")) -> None:
    """Start the FastAPI AI Lens API server."""
    container = _build_container(config_path)
    _initialize_database(container.config)
    application = create_app(container)
    uvicorn.run(application, host=container.config.api.host, port=container.config.api.port)


@app.command("doctor")
def doctor(config_path: ConfigPathOption = Path("config.yaml")) -> None:
    """Run production readiness checks without exposing credentials."""
    config = load_config(config_path)
    result = run_doctor(config)
    for check in result.checks:
        typer.echo(f"[{check['status']}] {check['name']}: {check['detail']}")
    for warning in result.warnings:
        typer.echo(f"warning: {warning}")
    for error in result.errors:
        typer.echo(f"error: {error}")
    if not result.healthy:
        raise typer.Exit(code=1)
    typer.echo("doctor: healthy")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
