"""FastAPI routes for the AI Lens dashboard."""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import ValidationError

from aws_ops_daemon.api.auth import (
    AuthUser,
    DashboardRole,
    make_auth_dependency,
    require_prompt_access,
    require_role,
)
from aws_ops_daemon.api.dashboard.exports import export_envelope
from aws_ops_daemon.api.dashboard.schemas import (
    AuthMeResponse,
    DashboardEnvelope,
    FilterOptionsResponse,
)
from aws_ops_daemon.api.dashboard.service import DashboardService
from aws_ops_daemon.api.filters import ALLOWED_EXPORT_FORMATS, GlobalFilters, PaginationParams
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.di import ApplicationContainer


def _parse_filters(
    account_id: str | None,
    region: str | None,
    environment: str | None,
    application: str | None,
    model: str | None,
    user_fingerprint: str | None,
    start_date: date | None,
    end_date: date | None,
    demo: bool,
) -> GlobalFilters:
    try:
        return GlobalFilters(
            account_id=account_id or None,
            region=region,
            environment=environment,
            application=application,
            model=model,
            user_fingerprint=user_fingerprint,
            start_date=start_date,
            end_date=end_date,
            demo=demo,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


def _parse_pagination(
    page: int,
    page_size: int,
    sort_by: str,
    sort_dir: str,
    config: AppConfig,
) -> PaginationParams:
    capped = min(page_size, config.api.max_page_size)
    try:
        return PaginationParams(
            page=page,
            page_size=capped,
            sort_by=sort_by,
            sort_dir=sort_dir,  # type: ignore[arg-type]
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


def create_dashboard_router(container: ApplicationContainer) -> APIRouter:
    # NOTE: avoid `from __future__ import annotations` in this module — FastAPI 0.165
    # needs concrete annotations to resolve Depends() inside factory closures.
    router = APIRouter(prefix="/api/v1", tags=["dashboard"])
    get_user = make_auth_dependency(container.config.api)
    service = DashboardService(container.config)

    def resolve_query(
        account_id: Annotated[str | None, Query(max_length=12)] = None,
        region: Annotated[str | None, Query(max_length=32)] = None,
        environment: Annotated[str | None, Query(max_length=64)] = None,
        application: Annotated[str | None, Query(max_length=128)] = None,
        model: Annotated[str | None, Query(max_length=256)] = None,
        user_fingerprint: Annotated[str | None, Query(max_length=128)] = None,
        start_date: Annotated[date | None, Query()] = None,
        end_date: Annotated[date | None, Query()] = None,
        demo: Annotated[bool, Query()] = False,
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=1000)] = 25,
        sort_by: Annotated[str, Query(max_length=64)] = "amount_usd",
        sort_dir: Annotated[str, Query(pattern=r"^(asc|desc)$")] = "desc",
    ) -> tuple[GlobalFilters, PaginationParams]:
        return (
            _parse_filters(
                account_id,
                region,
                environment,
                application,
                model,
                user_fingerprint,
                start_date,
                end_date,
                demo,
            ),
            _parse_pagination(page, page_size, sort_by, sort_dir, container.config),
        )

    def run_view(
        view: str,
        user: AuthUser,
        filters: GlobalFilters,
        pagination: PaginationParams,
        *,
        prompt_restricted: bool = False,
        **kwargs: Any,
    ) -> DashboardEnvelope:
        require_role(user, DashboardRole.VIEWER)
        if prompt_restricted:
            require_prompt_access(user)
        try:
            return service.build_view(view, filters, pagination, **kwargs)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/auth/me", response_model=AuthMeResponse)
    def auth_me(user: AuthUser = Depends(get_user)) -> AuthMeResponse:
        return AuthMeResponse(
            username=user.username,
            role=user.role.value,
            auth_enabled=user.auth_enabled,
            prompt_analytics_allowed=(
                user.role in {DashboardRole.PROMPT_READER, DashboardRole.ADMIN}
                or not user.auth_enabled
            ),
            demo_mode_configured=container.config.api.demo_mode,
        )

    @router.get("/filters/options", response_model=FilterOptionsResponse)
    def filter_options(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> FilterOptionsResponse:
        require_role(user, DashboardRole.VIEWER)
        filters, _ = query
        return service.filter_options(filters)

    @router.get("/dashboard/overview", response_model=DashboardEnvelope)
    def overview(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("overview", user, filters, pagination)

    @router.get("/dashboard/costs/models", response_model=DashboardEnvelope)
    def models(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("models", user, filters, pagination)

    @router.get("/dashboard/applications", response_model=DashboardEnvelope)
    def applications(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("applications", user, filters, pagination)

    @router.get("/dashboard/users", response_model=DashboardEnvelope)
    def users(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("users", user, filters, pagination)

    @router.get("/dashboard/prompts", response_model=DashboardEnvelope)
    def prompts(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("prompts", user, filters, pagination, prompt_restricted=True)

    @router.get("/dashboard/agents", response_model=DashboardEnvelope)
    def agents(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("agents", user, filters, pagination)

    @router.get("/dashboard/latency", response_model=DashboardEnvelope)
    def latency(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("latency", user, filters, pagination)

    @router.get("/dashboard/rag", response_model=DashboardEnvelope)
    def rag(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("rag", user, filters, pagination)

    @router.get("/dashboard/storage", response_model=DashboardEnvelope)
    def storage(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("storage", user, filters, pagination)

    @router.get("/dashboard/anomalies", response_model=DashboardEnvelope)
    def anomalies(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("anomalies", user, filters, pagination)

    @router.get("/dashboard/recommendations", response_model=DashboardEnvelope)
    def recommendations(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("recommendations", user, filters, pagination)

    @router.get("/dashboard/optimization-tracking", response_model=DashboardEnvelope)
    def optimization_tracking(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("optimization_tracking", user, filters, pagination)

    @router.get("/dashboard/simulator", response_model=DashboardEnvelope)
    def simulator(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("simulator", user, filters, pagination)

    @router.get("/dashboard/graph", response_model=DashboardEnvelope)
    def graph(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("graph", user, filters, pagination)

    @router.get("/dashboard/coverage", response_model=DashboardEnvelope)
    def coverage(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view("coverage", user, filters, pagination)

    @router.get("/dashboard/costs/drilldown", response_model=DashboardEnvelope)
    def cost_drilldown(
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
        level: Annotated[str, Query(max_length=32)] = "month",
        parent_id: Annotated[str | None, Query(max_length=256)] = None,
    ) -> DashboardEnvelope:
        filters, pagination = query
        return run_view(
            "drilldown",
            user,
            filters,
            pagination,
            level=level,
            parent_id=parent_id,
        )

    @router.get("/dashboard/export/{view}")
    def export_view(
        view: str,
        user: AuthUser = Depends(get_user),
        query: tuple[GlobalFilters, PaginationParams] = Depends(resolve_query),
        format: Annotated[str, Query()] = "json",
        as_attachment: Annotated[bool, Query()] = False,
    ) -> Any:
        require_role(user, DashboardRole.ANALYST)
        if view == "prompts":
            require_prompt_access(user)
        normalized = format.lower().strip()
        if normalized not in ALLOWED_EXPORT_FORMATS:
            raise HTTPException(status_code=400, detail="format must be csv, json, or markdown")
        filters, pagination = query
        try:
            envelope = service.build_view(view, filters, pagination)
            exported = export_envelope(envelope, normalized)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if as_attachment:
            return Response(
                content=exported.body,
                media_type=exported.content_type,
                headers={"Content-Disposition": f'attachment; filename="{exported.filename}"'},
            )
        return exported

    return router
