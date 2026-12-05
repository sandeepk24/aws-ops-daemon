"""CLI entrypoints for aws-ops-daemon."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
import uvicorn

from aws_ops_daemon.api import create_app
from aws_ops_daemon.collectors import CollectionWindow
from aws_ops_daemon.config import AppConfig, load_config
from aws_ops_daemon.di import ApplicationContainer
from aws_ops_daemon.db import SqliteRepository

app = typer.Typer(help="AWS Ops Daemon command line interface.")
ConfigPathOption = Annotated[Path, typer.Option("--config", exists=True, file_okay=True, dir_okay=False)]


def _build_container(config_path: Path) -> ApplicationContainer:
    config = load_config(config_path)
    container = ApplicationContainer(config=config)
    container.configure()
    return container


def _initialize_database(config: AppConfig) -> None:
    repository = SqliteRepository(database_path=config.storage.sqlite_path)
    repository.initialize()


@app.command("validate-config")
def validate_config(config_path: ConfigPathOption = Path("config.yaml")) -> None:
    """Validate the runtime config file."""
    config = load_config(config_path)
    typer.echo(
        f"valid config: app={config.app.name} accounts={len(config.aws.accounts)} "
        f"read_only={config.app.read_only} allow_llm_invocations={config.app.allow_llm_invocations}"
    )


@app.command("serve")
def serve(config_path: ConfigPathOption = Path("config.yaml")) -> None:
    """Start the FastAPI server."""
    container = _build_container(config_path)
    _initialize_database(container.config)
    application = create_app(container)
    uvicorn.run(application, host=container.config.api.host, port=container.config.api.port)


@app.command("collect")
def collect(
    config_path: ConfigPathOption = Path("config.yaml"),
    dry_run: bool = typer.Option(True, "--dry-run/--execute"),
) -> None:
    """Describe the collection plan without executing collectors."""
    container = _build_container(config_path)
    window = CollectionWindow.from_lookback_hours(container.config.aws.collection.default_lookback_hours)
    enabled_targets = [
        (account.name, region)
        for account in container.config.aws.accounts
        if account.enabled
        for region in account.regions
    ]
    if not dry_run:
        raise typer.BadParameter("collector execution is not implemented in this scaffold; use --dry-run")
    typer.echo(
        f"dry-run collection stub for {len(enabled_targets)} targets "
        f"from {window.start_time.isoformat()} to {window.end_time.isoformat()}"
    )


@app.command("analyze")
def analyze(config_path: ConfigPathOption = Path("config.yaml")) -> None:
    """Describe the analytics plan without executing analytics engines."""
    config = load_config(config_path)
    enabled_lenses = [lens for lens, enabled in config.features.model_dump().items() if enabled]
    typer.echo(
        "analysis stub only; enabled lenses: " + ", ".join(sorted(enabled_lenses))
    )
