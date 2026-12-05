"""FastAPI application factory."""

from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from aws_ops_daemon.analytics import build_analytics_registry
from aws_ops_daemon.analytics.base import StubAnalyticsEngine
from aws_ops_daemon.api.auth import (
    AuthUser,
    DashboardRole,
    make_auth_dependency,
    require_prompt_access,
    require_role,
)
from aws_ops_daemon.api.dashboard import create_dashboard_router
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
    RecommendationEvaluateRequest,
    RecommendationEvaluateResponse,
    RecommendationRulesetResponse,
    StatusResponse,
    StorageOptimizationSummaryResponse,
)
from aws_ops_daemon.collectors import build_collector_registry
from aws_ops_daemon.collectors.base import StubCollector
from aws_ops_daemon.di import ApplicationContainer
from aws_ops_daemon.finops.repository import FinOpsRepository
from aws_ops_daemon.inventory.repository import InventoryRepository
from aws_ops_daemon.latency.repository import LatencyRepository
from aws_ops_daemon.agentops.repository import AgentOpsRepository
from aws_ops_daemon.prompts.redaction import install_prompt_log_filter
from aws_ops_daemon.prompts.repository import PromptAnalyticsRepository
from aws_ops_daemon.rag.repository import RagAnalyticsRepository
from aws_ops_daemon.recommendations import build_recommendation_registry
from aws_ops_daemon.recommendations.base import StubRecommendationRule
from aws_ops_daemon.recommendations.engine.context import build_context
from aws_ops_daemon.recommendations.engine.service import RecommendationEngineService
from aws_ops_daemon.storage_opt.repository import StorageOptimizationRepository


def create_app(container: ApplicationContainer) -> FastAPI:
    """Create the FastAPI application."""
    # Block prompt/response payload dumps on the API process logger tree.
    install_prompt_log_filter("aws_ops_daemon")

    app = FastAPI(title=container.config.app.name)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(container.config.api.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept"],
    )
    app.include_router(create_dashboard_router(container))
    auth = make_auth_dependency(container.config.api)

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(status="ok", app_name=container.config.app.name)

    @app.get("/config/status", response_model=ConfigStatusResponse)
    def config_status(user: Annotated[AuthUser, Depends(auth)]) -> ConfigStatusResponse:
        require_role(user, DashboardRole.VIEWER)
        enabled_accounts = sum(1 for account in container.config.aws.accounts if account.enabled)
        return ConfigStatusResponse(
            read_only=container.config.app.read_only,
            allow_llm_invocations=container.config.app.allow_llm_invocations,
            enabled_accounts=enabled_accounts,
            default_region=container.config.aws.default_region,
        )

    @app.get("/status", response_model=StatusResponse)
    def status(user: Annotated[AuthUser, Depends(auth)]) -> StatusResponse:
        require_role(user, DashboardRole.VIEWER)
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
    def inventory_latest(user: Annotated[AuthUser, Depends(auth)]) -> InventorySummaryResponse:
        require_role(user, DashboardRole.VIEWER)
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
    def finops_latest(user: Annotated[AuthUser, Depends(auth)]) -> FinOpsSummaryResponse:
        require_role(user, DashboardRole.VIEWER)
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
    def latency_latest(user: Annotated[AuthUser, Depends(auth)]) -> LatencySummaryResponse:
        require_role(user, DashboardRole.VIEWER)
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
    def prompts_latest(user: Annotated[AuthUser, Depends(auth)]) -> PromptAnalyticsSummaryResponse:
        require_prompt_access(user)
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
    def rag_latest(user: Annotated[AuthUser, Depends(auth)]) -> RagAnalyticsSummaryResponse:
        require_role(user, DashboardRole.VIEWER)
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
    def storage_latest(
        user: Annotated[AuthUser, Depends(auth)],
    ) -> StorageOptimizationSummaryResponse:
        require_role(user, DashboardRole.VIEWER)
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
    def agentops_latest(user: Annotated[AuthUser, Depends(auth)]) -> AgentOpsSummaryResponse:
        require_role(user, DashboardRole.VIEWER)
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

    @app.get("/recommendations/ruleset", response_model=RecommendationRulesetResponse)
    def recommendations_ruleset(
        user: Annotated[AuthUser, Depends(auth)],
    ) -> RecommendationRulesetResponse:
        require_role(user, DashboardRole.VIEWER)
        service = RecommendationEngineService(
            settings=container.config.recommendation_engine
        )
        return RecommendationRulesetResponse(
            ruleset_id=service.ruleset.ruleset_id,
            version=service.ruleset.version,
            rule_count=len(service.ruleset.rules),
            rule_ids=[rule.id for rule in service.ruleset.rules],
            conservative_factor=service.conservative_factor,
            prevent_double_counting=container.config.recommendation_engine.prevent_double_counting,
            auto_apply_remediations=False,
            claim_guaranteed_savings=False,
        )

    @app.post("/recommendations/evaluate", response_model=RecommendationEvaluateResponse)
    def recommendations_evaluate(
        body: RecommendationEvaluateRequest,
        user: Annotated[AuthUser, Depends(auth)],
    ) -> RecommendationEvaluateResponse:
        require_role(user, DashboardRole.ANALYST)
        service = RecommendationEngineService(
            settings=container.config.recommendation_engine
        )
        context = build_context(
            metrics=body.metrics,
            labels=body.labels,
            account_id=body.account_id,
            environment=body.environment,
            measurement_period=body.measurement_period,
        )
        report = service.evaluate(context, include_what_if=body.include_what_if)
        return RecommendationEvaluateResponse(
            report_id=report.report_id,
            ruleset_id=report.ruleset_id,
            ruleset_version=report.ruleset_version,
            state=report.state.value,
            summary=report.summary,
            finding_count=len(report.findings),
            total_raw_projected_savings_usd=report.total_raw_projected_savings_usd,
            total_allocated_savings_usd=report.total_allocated_savings_usd,
            double_counting_prevented=report.double_counting_prevented,
            auto_applied=False,
            savings_guaranteed=False,
            findings=[f.model_dump(mode="json") for f in report.findings],
            what_if_results=[w.model_dump(mode="json") for w in report.what_if_results],
            metrics=report.metrics,
            notes=list(report.notes),
        )

    return app
