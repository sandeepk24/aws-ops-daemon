"""FastAPI application factory."""

from __future__ import annotations

from fastapi import FastAPI

from aws_ops_daemon.analytics import build_analytics_registry
from aws_ops_daemon.api.schemas import (
    ConfigStatusResponse,
    HealthResponse,
    InventorySummaryResponse,
    LensStatusItem,
    StatusResponse,
)
from aws_ops_daemon.collectors import build_collector_registry
from aws_ops_daemon.di import ApplicationContainer
from aws_ops_daemon.inventory.repository import InventoryRepository
from aws_ops_daemon.recommendations import build_recommendation_registry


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
        collector_registry = build_collector_registry()
        analytics_registry = build_analytics_registry()
        recommendation_registry = build_recommendation_registry()

        lenses = [
            LensStatusItem(
                lens=lens,
                collector_stub=True,
                analytics_stub=True,
                recommendation_stub=True,
            )
            for lens in sorted(
                set(collector_registry) | set(analytics_registry) | set(recommendation_registry)
            )
        ]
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

    return app
