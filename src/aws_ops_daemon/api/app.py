"""FastAPI application factory."""

from __future__ import annotations

from fastapi import FastAPI

from aws_ops_daemon.analytics import build_analytics_registry
from aws_ops_daemon.api.schemas import (
    AgentOpsSummaryResponse,
    ConfigStatusResponse,
    FinOpsSummaryResponse,
    HealthResponse,
    InventorySummaryResponse,
    LatencySummaryResponse,
    LensStatusItem,
    PromptAnalyticsSummaryResponse,
    RagAnalyticsSummaryResponse,
    StatusResponse,
    StorageOptimizationSummaryResponse,
)
from aws_ops_daemon.collectors import build_collector_registry
from aws_ops_daemon.di import ApplicationContainer
from aws_ops_daemon.finops.repository import FinOpsRepository
from aws_ops_daemon.inventory.repository import InventoryRepository
from aws_ops_daemon.latency.repository import LatencyRepository
from aws_ops_daemon.prompts.repository import PromptAnalyticsRepository
from aws_ops_daemon.agentops.repository import AgentOpsRepository
from aws_ops_daemon.rag.repository import RagAnalyticsRepository
from aws_ops_daemon.recommendations import build_recommendation_registry
from aws_ops_daemon.storage_opt.repository import StorageOptimizationRepository
from aws_ops_daemon.recommendations.base import StubRecommendationRule
from aws_ops_daemon.analytics.base import StubAnalyticsEngine
from aws_ops_daemon.collectors.base import StubCollector


def create_app(container: ApplicationContainer) -> FastAPI:
    """Create the FastAPI application."""
    app = FastAPI(title=container.config.app.name)

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(status="ok", app_name=container.config.app.name)

    @app.get("/config/status", response_model=ConfigStatusResponse)
    def config_status() -> ConfigStatusResponse:
        enabled_accounts = sum(1 for account in container.config.aws.accounts if account.enabled)
        return ConfigStatusResponse(
            read_only=container.config.app.read_only,
            allow_llm_invocations=container.config.app.allow_llm_invocations,
            enabled_accounts=enabled_accounts,
            default_region=container.config.aws.default_region,
        )

    @app.get("/status", response_model=StatusResponse)
    def status() -> StatusResponse:
        collector_registry = build_collector_registry(container.config)
        analytics_registry = build_analytics_registry(container.config)
        recommendation_registry = build_recommendation_registry()

        lenses = []
        for lens in sorted(
            set(collector_registry) | set(analytics_registry) | set(recommendation_registry)
        ):
            collector = collector_registry.get(lens)
            analytics = analytics_registry.get(lens)
            recommendation = recommendation_registry.get(lens)
            lenses.append(
                LensStatusItem(
                    lens=lens,
                    collector_stub=isinstance(collector, StubCollector),
                    analytics_stub=isinstance(analytics, StubAnalyticsEngine),
                    recommendation_stub=isinstance(recommendation, StubRecommendationRule),
                )
            )
        return StatusResponse(lenses=lenses)

    @app.get("/inventory/latest", response_model=InventorySummaryResponse)
    def inventory_latest() -> InventorySummaryResponse:
        repository = InventoryRepository(container.config.storage.sqlite_path)
        repository.initialize()
        latest = repository.latest_snapshot_summary()
        if latest is None:
            return InventorySummaryResponse(message="No inventory snapshots have been persisted yet.")
        return InventorySummaryResponse(
            snapshot_id=str(latest["snapshot_id"]),
            created_at=str(latest["created_at"]),
            state=str(latest["state"]),
            summary=latest["summary"] if isinstance(latest["summary"], dict) else None,
        )

    @app.get("/finops/latest", response_model=FinOpsSummaryResponse)
    def finops_latest() -> FinOpsSummaryResponse:
        repository = FinOpsRepository(container.config.storage.sqlite_path)
        repository.initialize()
        latest = repository.latest_summary()
        if latest is None:
            return FinOpsSummaryResponse(message="No FinOps snapshots have been persisted yet.")
        return FinOpsSummaryResponse(
            snapshot_id=str(latest["snapshot_id"]),
            created_at=str(latest["created_at"]),
            state=str(latest["state"]),
            summary=str(latest["summary"]),
            metrics=latest["metrics"] if isinstance(latest["metrics"], dict) else None,
        )

    @app.get("/latency/latest", response_model=LatencySummaryResponse)
    def latency_latest() -> LatencySummaryResponse:
        repository = LatencyRepository(container.config.storage.sqlite_path)
        repository.initialize()
        latest = repository.latest_summary()
        if latest is None:
            return LatencySummaryResponse(message="No latency snapshots have been persisted yet.")
        return LatencySummaryResponse(
            snapshot_id=str(latest["snapshot_id"]),
            created_at=str(latest["created_at"]),
            state=str(latest["state"]),
            summary=str(latest["summary"]),
            metrics=latest["metrics"] if isinstance(latest["metrics"], dict) else None,
        )

    @app.get("/prompts/latest", response_model=PromptAnalyticsSummaryResponse)
    def prompts_latest() -> PromptAnalyticsSummaryResponse:
        repository = PromptAnalyticsRepository(container.config.storage.sqlite_path)
        repository.initialize()
        latest = repository.latest_summary()
        if latest is None:
            return PromptAnalyticsSummaryResponse(
                message="No prompt analytics snapshots have been persisted yet."
            )
        return PromptAnalyticsSummaryResponse(
            snapshot_id=str(latest["snapshot_id"]),
            created_at=str(latest["created_at"]),
            state=str(latest["state"]),
            summary=str(latest["summary"]),
            metrics=latest["metrics"] if isinstance(latest["metrics"], dict) else None,
        )

    @app.get("/rag/latest", response_model=RagAnalyticsSummaryResponse)
    def rag_latest() -> RagAnalyticsSummaryResponse:
        repository = RagAnalyticsRepository(container.config.storage.sqlite_path)
        repository.initialize()
        latest = repository.latest_summary()
        if latest is None:
            return RagAnalyticsSummaryResponse(
                message="No RAG analytics snapshots have been persisted yet."
            )
        return RagAnalyticsSummaryResponse(
            snapshot_id=str(latest["snapshot_id"]),
            created_at=str(latest["created_at"]),
            state=str(latest["state"]),
            summary=str(latest["summary"]),
            metrics=latest["metrics"] if isinstance(latest["metrics"], dict) else None,
        )

    @app.get("/storage/latest", response_model=StorageOptimizationSummaryResponse)
    def storage_latest() -> StorageOptimizationSummaryResponse:
        repository = StorageOptimizationRepository(container.config.storage.sqlite_path)
        repository.initialize()
        latest = repository.latest_summary()
        if latest is None:
            return StorageOptimizationSummaryResponse(
                message="No storage optimization snapshots have been persisted yet."
            )
        return StorageOptimizationSummaryResponse(
            snapshot_id=str(latest["snapshot_id"]),
            created_at=str(latest["created_at"]),
            state=str(latest["state"]),
            summary=str(latest["summary"]),
            metrics=latest["metrics"] if isinstance(latest["metrics"], dict) else None,
        )

    @app.get("/agentops/latest", response_model=AgentOpsSummaryResponse)
    def agentops_latest() -> AgentOpsSummaryResponse:
        repository = AgentOpsRepository(container.config.storage.sqlite_path)
        repository.initialize()
        latest = repository.latest_summary()
        if latest is None:
            return AgentOpsSummaryResponse(
                message="No AgentOps snapshots have been persisted yet."
            )
        return AgentOpsSummaryResponse(
            snapshot_id=str(latest["snapshot_id"]),
            created_at=str(latest["created_at"]),
            state=str(latest["state"]),
            summary=str(latest["summary"]),
            metrics=latest["metrics"] if isinstance(latest["metrics"], dict) else None,
        )

    return app
