"""CLI entrypoints for aws-ops-daemon."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
import uvicorn

from aws_ops_daemon.analytics import build_analytics_registry
from aws_ops_daemon.analytics.base import AnalyticsRequest
from aws_ops_daemon.api import create_app
from aws_ops_daemon.aws.session import SessionTarget
from aws_ops_daemon.collectors import CollectionWindow, build_collector_registry
from aws_ops_daemon.collectors.base import CollectorRunRequest
from aws_ops_daemon.config import AppConfig, load_config
from aws_ops_daemon.db import SqliteRepository
from aws_ops_daemon.di import ApplicationContainer
from aws_ops_daemon.finops.api_catalog import validate_finops_api_catalog
from aws_ops_daemon.finops.iam_policy import write_finops_least_privilege_policy
from aws_ops_daemon.finops.repository import FinOpsRepository
from aws_ops_daemon.finops.service import BedrockFinOpsService
from aws_ops_daemon.inventory.api_catalog import validate_inventory_api_catalog
from aws_ops_daemon.inventory.iam_policy import write_least_privilege_policy
from aws_ops_daemon.inventory.orchestrator import InventoryDiscoveryService
from aws_ops_daemon.inventory.repository import InventoryRepository
from aws_ops_daemon.latency.api_catalog import validate_latency_api_catalog
from aws_ops_daemon.latency.iam_policy import write_latency_least_privilege_policy
from aws_ops_daemon.latency.repository import LatencyRepository
from aws_ops_daemon.latency.service import LatencyAnalysisService
from aws_ops_daemon.prompts.api_catalog import validate_prompts_api_catalog
from aws_ops_daemon.prompts.iam_policy import write_prompts_least_privilege_policy
from aws_ops_daemon.prompts.repository import PromptAnalyticsRepository
from aws_ops_daemon.prompts.service import PromptAnalyticsService
from aws_ops_daemon.rag.api_catalog import validate_rag_api_catalog
from aws_ops_daemon.rag.iam_policy import write_rag_least_privilege_policy
from aws_ops_daemon.rag.repository import RagAnalyticsRepository
from aws_ops_daemon.rag.service import RagAnalyticsService
from aws_ops_daemon.recommendations import build_recommendation_registry
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState
from aws_ops_daemon.agentops.api_catalog import validate_agentops_api_catalog
from aws_ops_daemon.agentops.iam_policy import write_agentops_least_privilege_policy
from aws_ops_daemon.agentops.repository import AgentOpsRepository
from aws_ops_daemon.agentops.service import AgentOpsService
from aws_ops_daemon.storage_opt.api_catalog import validate_storage_opt_api_catalog
from aws_ops_daemon.storage_opt.iam_policy import write_storage_opt_least_privilege_policy
from aws_ops_daemon.storage_opt.repository import StorageOptimizationRepository
from aws_ops_daemon.storage_opt.service import StorageOptimizationService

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
    InventoryRepository(config.storage.sqlite_path).initialize()
    FinOpsRepository(config.storage.sqlite_path).initialize()
    LatencyRepository(config.storage.sqlite_path).initialize()
    PromptAnalyticsRepository(config.storage.sqlite_path).initialize()
    RagAnalyticsRepository(config.storage.sqlite_path).initialize()
    StorageOptimizationRepository(config.storage.sqlite_path).initialize()
    AgentOpsRepository(config.storage.sqlite_path).initialize()


@app.command("validate-config")
def validate_config(config_path: ConfigPathOption = Path("config.yaml")) -> None:
    """Validate the runtime config file."""
    config = load_config(config_path)
    typer.echo(
        f"valid config: app={config.app.name} accounts={len(config.aws.accounts)} "
        f"read_only={config.app.read_only} allow_llm_invocations={config.app.allow_llm_invocations} "
        f"finops_ce={config.finops.cost_explorer_enabled} "
        f"finops_cur={config.finops.cur_athena.enabled} "
        f"latency_cw={config.latency.cloudwatch_enabled} "
        f"prompts_cw={config.prompts.cloudwatch_logs_enabled} "
        f"rag_kb={config.rag.discover_knowledge_bases} "
        f"storage_opt={config.features.storage_optimization} "
        f"agentops={config.features.agentops}"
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
    lens: str = typer.Option("bedrock_finops", "--lens"),
) -> None:
    """Run a lens collector. Implemented lenses support --execute."""
    container = _build_container(config_path)
    window = CollectionWindow.from_lookback_hours(container.config.aws.collection.default_lookback_hours)
    registry = build_collector_registry(container.config)
    collector = registry.get(lens)
    if collector is None:
        raise typer.BadParameter(f"unknown lens: {lens}")
    account = next(account for account in container.config.aws.accounts if account.enabled)
    request = CollectorRunRequest(
        target=SessionTarget(account=account, region=container.config.aws.default_region),
        window=window,
        dry_run=dry_run,
    )
    if dry_run:
        typer.echo(
            f"dry-run collection for lens={lens} "
            f"from {window.start_time.isoformat()} to {window.end_time.isoformat()}"
        )
        return
    envelope = collector.collect(request)
    typer.echo(f"collected lens={lens} state={envelope.state.value} reason={envelope.reason}")


@app.command("discover-inventory")
def discover_inventory(
    config_path: ConfigPathOption = Path("config.yaml"),
    persist: bool = typer.Option(True, "--persist/--no-persist"),
) -> None:
    """Discover Bedrock/AI resources across configured accounts and regions (read-only)."""
    container = _build_container(config_path)
    service = InventoryDiscoveryService(
        config=container.config,
        session_factory=container.session_factory,
    )
    snapshot = service.discover(persist=persist)
    typer.echo(
        "inventory snapshot "
        f"id={snapshot.snapshot_id} state={snapshot.state.value} "
        f"resources={len(snapshot.resources)} edges={len(snapshot.edges)} "
        f"errors={len(snapshot.errors)} persist={persist}"
    )


@app.command("generate-inventory-policy")
def generate_inventory_policy(
    config_path: ConfigPathOption = Path("config.yaml"),
    output: Path = typer.Option(Path("policies/aws-ops-daemon-inventory-readonly.json"), "--output"),
) -> None:
    """Generate a least-privilege IAM policy for inventory discovery APIs."""
    config = load_config(config_path)
    validate_inventory_api_catalog()
    role_arns = [account.role_arn for account in config.aws.accounts]
    path = write_least_privilege_policy(output, role_arns=role_arns)
    typer.echo(f"wrote least-privilege inventory policy to {path}")


@app.command("analyze-finops")
def analyze_finops(
    config_path: ConfigPathOption = Path("config.yaml"),
    persist: bool = typer.Option(True, "--persist/--no-persist"),
) -> None:
    """Run Bedrock FinOps cost analytics (Cost Explorer / CUR / Pricing)."""
    container = _build_container(config_path)
    service = BedrockFinOpsService(config=container.config, session_factory=container.session_factory)
    snapshot = service.analyze(persist=persist)
    typer.echo(
        "finops snapshot "
        f"id={snapshot.snapshot_id} state={snapshot.state.value} "
        f"lines={len(snapshot.line_items)} anomalies={len(snapshot.anomalies)} "
        f"actual_usd={snapshot.metrics.get('actual_total_usd', 0.0):.4f}"
    )


@app.command("generate-finops-policy")
def generate_finops_policy(
    config_path: ConfigPathOption = Path("config.yaml"),
    output: Path = typer.Option(Path("policies/aws-ops-daemon-finops-readonly.json"), "--output"),
) -> None:
    """Generate a least-privilege IAM policy for Bedrock FinOps APIs."""
    config = load_config(config_path)
    validate_finops_api_catalog()
    role_arns = [account.role_arn for account in config.aws.accounts]
    path = write_finops_least_privilege_policy(output, role_arns=role_arns)
    typer.echo(f"wrote least-privilege FinOps policy to {path}")


@app.command("analyze-latency")
def analyze_latency(
    config_path: ConfigPathOption = Path("config.yaml"),
    persist: bool = typer.Option(True, "--persist/--no-persist"),
) -> None:
    """Run CloudWatch latency / model-performance analytics."""
    container = _build_container(config_path)
    service = LatencyAnalysisService(
        config=container.config,
        session_factory=container.session_factory,
    )
    snapshot = service.analyze(persist=persist)
    typer.echo(
        "latency snapshot "
        f"id={snapshot.snapshot_id} state={snapshot.state.value} "
        f"metrics={len(snapshot.discovered_metrics)} grains={len(snapshot.rates)} "
        f"bottlenecks={len(snapshot.bottlenecks)}"
    )


@app.command("generate-latency-policy")
def generate_latency_policy(
    config_path: ConfigPathOption = Path("config.yaml"),
    output: Path = typer.Option(Path("policies/aws-ops-daemon-latency-readonly.json"), "--output"),
) -> None:
    """Generate a least-privilege IAM policy for latency / CloudWatch APIs."""
    config = load_config(config_path)
    validate_latency_api_catalog()
    role_arns = [account.role_arn for account in config.aws.accounts]
    path = write_latency_least_privilege_policy(output, role_arns=role_arns)
    typer.echo(f"wrote least-privilege latency policy to {path}")


@app.command("analyze-prompts")
def analyze_prompts(
    config_path: ConfigPathOption = Path("config.yaml"),
    persist: bool = typer.Option(True, "--persist/--no-persist"),
) -> None:
    """Run secure Bedrock invocation-log / prompt analytics."""
    container = _build_container(config_path)
    service = PromptAnalyticsService(
        config=container.config,
        session_factory=container.session_factory,
    )
    snapshot = service.analyze(persist=persist)
    typer.echo(
        "prompt analytics snapshot "
        f"id={snapshot.snapshot_id} state={snapshot.state.value} "
        f"records={len(snapshot.records)} expensive={len(snapshot.expensive_prompts)} "
        f"duplicates={len(snapshot.duplicates)}"
    )


@app.command("generate-prompts-policy")
def generate_prompts_policy(
    config_path: ConfigPathOption = Path("config.yaml"),
    output: Path = typer.Option(Path("policies/aws-ops-daemon-prompts-readonly.json"), "--output"),
) -> None:
    """Generate a least-privilege IAM policy for invocation-log analytics APIs."""
    config = load_config(config_path)
    validate_prompts_api_catalog()
    role_arns = [account.role_arn for account in config.aws.accounts]
    path = write_prompts_least_privilege_policy(
        output, role_arns=role_arns, settings=config.prompts
    )
    typer.echo(f"wrote least-privilege prompts policy to {path}")


@app.command("analyze-rag")
def analyze_rag(
    config_path: ConfigPathOption = Path("config.yaml"),
    persist: bool = typer.Option(True, "--persist/--no-persist"),
) -> None:
    """Run Knowledge Base / RAG analytics (passive telemetry; no RetrieveAndGenerate)."""
    container = _build_container(config_path)
    service = RagAnalyticsService(
        config=container.config,
        session_factory=container.session_factory,
    )
    snapshot = service.analyze(persist=persist)
    typer.echo(
        "rag analytics snapshot "
        f"id={snapshot.snapshot_id} state={snapshot.state.value} "
        f"kbs={len(snapshot.knowledge_bases)} sources={len(snapshot.data_sources)} "
        f"jobs={len(snapshot.ingestion_jobs)} recommendations={len(snapshot.recommendations)}"
    )


@app.command("generate-rag-policy")
def generate_rag_policy(
    config_path: ConfigPathOption = Path("config.yaml"),
    output: Path = typer.Option(Path("policies/aws-ops-daemon-rag-readonly.json"), "--output"),
    include_retrieve: bool = typer.Option(
        False,
        "--include-retrieve/--no-include-retrieve",
        help="Include bedrock:Retrieve for authorized evaluation only.",
    ),
) -> None:
    """Generate a least-privilege IAM policy for RAG analytics APIs."""
    config = load_config(config_path)
    validate_rag_api_catalog()
    role_arns = [account.role_arn for account in config.aws.accounts]
    path = write_rag_least_privilege_policy(
        output, role_arns=role_arns, include_retrieve=include_retrieve
    )
    typer.echo(f"wrote least-privilege RAG policy to {path}")


@app.command("analyze-storage")
def analyze_storage(
    config_path: ConfigPathOption = Path("config.yaml"),
    persist: bool = typer.Option(True, "--persist/--no-persist"),
) -> None:
    """Run AI S3 / vector storage optimization analytics (read-only)."""
    container = _build_container(config_path)
    service = StorageOptimizationService(
        config=container.config,
        session_factory=container.session_factory,
    )
    snapshot = service.analyze(persist=persist)
    typer.echo(
        "storage optimization snapshot "
        f"id={snapshot.snapshot_id} state={snapshot.state.value} "
        f"s3={len(snapshot.ai_s3_resources)} buckets={len(snapshot.bucket_analyses)} "
        f"vectors={len(snapshot.vector_backends)} recommendations={len(snapshot.recommendations)}"
    )


@app.command("generate-storage-policy")
def generate_storage_policy(
    config_path: ConfigPathOption = Path("config.yaml"),
    output: Path = typer.Option(
        Path("policies/aws-ops-daemon-storage-opt-readonly.json"), "--output"
    ),
) -> None:
    """Generate a least-privilege IAM policy for storage optimization APIs."""
    config = load_config(config_path)
    validate_storage_opt_api_catalog()
    role_arns = [account.role_arn for account in config.aws.accounts]
    path = write_storage_opt_least_privilege_policy(output, role_arns=role_arns)
    typer.echo(f"wrote least-privilege storage optimization policy to {path}")


@app.command("analyze-agentops")
def analyze_agentops(
    config_path: ConfigPathOption = Path("config.yaml"),
    persist: bool = typer.Option(True, "--persist/--no-persist"),
) -> None:
    """Run AgentOps analytics over AgentCore/OTel/X-Ray traces (read-only)."""
    container = _build_container(config_path)
    service = AgentOpsService(
        config=container.config,
        session_factory=container.session_factory,
    )
    snapshot = service.analyze(persist=persist)
    typer.echo(
        "agentops snapshot "
        f"id={snapshot.snapshot_id} state={snapshot.state.value} "
        f"traces={len(snapshot.graphs)} findings={len(snapshot.findings)} "
        f"incomplete={snapshot.coverage.incomplete_traces} "
        f"recommendations={len(snapshot.recommendations)}"
    )


@app.command("generate-agentops-policy")
def generate_agentops_policy(
    config_path: ConfigPathOption = Path("config.yaml"),
    output: Path = typer.Option(
        Path("policies/aws-ops-daemon-agentops-readonly.json"), "--output"
    ),
) -> None:
    """Generate a least-privilege IAM policy for AgentOps APIs."""
    config = load_config(config_path)
    validate_agentops_api_catalog()
    role_arns = [account.role_arn for account in config.aws.accounts]
    path = write_agentops_least_privilege_policy(output, role_arns=role_arns)
    typer.echo(f"wrote least-privilege AgentOps policy to {path}")


@app.command("analyze")
def analyze(
    config_path: ConfigPathOption = Path("config.yaml"),
    lens: str = typer.Option("bedrock_finops", "--lens"),
) -> None:
    """Run analytics for an implemented lens."""
    container = _build_container(config_path)
    registry = build_analytics_registry(container.config)
    engine = registry.get(lens)
    if engine is None:
        raise typer.BadParameter(f"unknown lens: {lens}")
    result = engine.analyze(
        AnalyticsRequest(
            lens=lens,
            dataset=MissingDataEnvelope(state=MissingDataState.AVAILABLE, reason="cli analyze"),
            metadata={},
        )
    )
    recommendations = build_recommendation_registry()[lens].evaluate(result)
    typer.echo(f"analytics lens={lens} state={result.data_state.state.value} summary={result.summary}")
    typer.echo(f"metrics={result.metrics}")
    typer.echo(f"recommendations={len(recommendations)}")
