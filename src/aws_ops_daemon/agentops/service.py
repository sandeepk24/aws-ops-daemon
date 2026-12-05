"""AgentOps orchestration over AgentCore, OTel/X-Ray, and application logs."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from aws_ops_daemon.agentops.analytics import analyze_execution_graphs
from aws_ops_daemon.agentops.api_catalog import validate_agentops_api_catalog
from aws_ops_daemon.agentops.graph import reconstruct_execution_graphs
from aws_ops_daemon.agentops.models import (
    AgentOpsCoverageReport,
    AgentOpsSnapshot,
    AgentSpanRecord,
    TraceCompleteness,
)
from aws_ops_daemon.agentops.query_controls import AgentOpsQueryBudget, resolve_agentops_window
from aws_ops_daemon.agentops.recommendations import generate_agentops_recommendations
from aws_ops_daemon.agentops.repository import AgentOpsRepository, snapshot_state
from aws_ops_daemon.agentops.sources.agentcore import AgentCoreInsightsSource
from aws_ops_daemon.agentops.sources.logs import AgentLogSource
from aws_ops_daemon.agentops.sources.xray import AgentXRayTraceSource
from aws_ops_daemon.agentops.visualize import build_dependency_graphs, build_waterfalls
from aws_ops_daemon.aws.guards import ensure_read_only
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.inventory.concurrency import run_bounded
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.agentops")


class AgentOpsService:
    def __init__(
        self,
        config: AppConfig,
        session_factory: AwsSessionFactory | None = None,
        repository: AgentOpsRepository | None = None,
    ) -> None:
        self._config = config
        self._session_factory = session_factory or AwsSessionFactory()
        self._repository = repository or AgentOpsRepository(config.storage.sqlite_path)

    def analyze(
        self,
        *,
        persist: bool = True,
        provided_spans: list[AgentSpanRecord] | None = None,
        provided_insights: list[dict] | None = None,
    ) -> AgentOpsSnapshot:
        ensure_read_only(self._config)
        if not self._config.features.agentops:
            return AgentOpsSnapshot(
                snapshot_id=str(uuid.uuid4()),
                state=MissingDataState.MISSING,
                summary="agentops feature flag is disabled",
            )
        validate_agentops_api_catalog()
        self._repository.initialize()

        spans: list[AgentSpanRecord] = list(provided_spans or [])
        insights: list[dict] = list(provided_insights or [])
        errors: list[str] = []
        notes: list[str] = []

        targets = [
            SessionTarget(account=account, region=region)
            for account in self._config.aws.accounts
            if account.enabled
            for region in account.regions
        ]
        lookback = self._config.aws.collection.default_lookback_hours
        agentops_settings = self._config.agentops
        if (
            agentops_settings.cloudwatch_logs_enabled
            and not agentops_settings.cloudwatch_log_group_names
            and self._config.prompts.cloudwatch_log_group_names
        ):
            agentops_settings = agentops_settings.model_copy(
                update={
                    "cloudwatch_log_group_names": list(
                        self._config.prompts.cloudwatch_log_group_names
                    )
                }
            )
            notes.append("reused_prompts_cloudwatch_log_group_names")

        xray = AgentXRayTraceSource(agentops_settings, self._session_factory)
        logs = AgentLogSource(agentops_settings, self._session_factory)
        agentcore = AgentCoreInsightsSource(agentops_settings, self._session_factory)

        def _collect_target(target: SessionTarget) -> dict[str, object]:
            watermark = self._repository.get_watermark(target.account.account_id, target.region)
            start, end, incremental = resolve_agentops_window(
                self._config.agentops,
                lookback_hours=lookback,
                watermark=watermark,
            )
            budget = AgentOpsQueryBudget(
                settings=self._config.agentops,
                window_start=start,
                window_end=end,
                incremental=incremental,
            )
            result: dict[str, object] = {
                "target": target,
                "budget": budget,
                "spans": [],
                "insights": [],
                "error": None,
            }
            try:
                collected: list[AgentSpanRecord] = []
                if provided_spans is None:
                    collected.extend(xray.collect(target=target, budget=budget))
                    collected.extend(logs.collect(target=target, budget=budget))
                if provided_insights is None:
                    result["insights"] = agentcore.collect(target=target, budget=budget)
                result["spans"] = collected
            except Exception as exc:
                LOGGER.exception(
                    "AgentOps collection failed for %s/%s",
                    target.account.account_id,
                    target.region,
                )
                result["error"] = (
                    f"{target.account.account_id}/{target.region}:{type(exc).__name__}:{exc}"
                )
            return result

        if targets and (provided_spans is None or provided_insights is None):
            collected = run_bounded(
                targets,
                _collect_target,
                max_workers=min(
                    self._config.aws.collection.max_parallel_accounts
                    * self._config.aws.collection.max_parallel_regions,
                    max(1, len(targets)),
                ),
            )
            for item in collected:
                budget = item["budget"]
                assert isinstance(budget, AgentOpsQueryBudget)
                notes.extend(budget.notes)
                if item["error"]:
                    errors.append(str(item["error"]))
                if provided_spans is None:
                    spans.extend(item["spans"])  # type: ignore[arg-type]
                if provided_insights is None:
                    insights.extend(item["insights"])  # type: ignore[arg-type]
                target = item["target"]
                assert isinstance(target, SessionTarget)
                if persist and item["error"] is None:
                    self._repository.set_watermark(
                        target.account.account_id, target.region, budget.window_end
                    )

        if provided_spans is not None and not self._config.agentops.accept_provided_otel_spans:
            spans = []
            notes.append("provided_otel_spans_rejected_by_config")

        graphs = reconstruct_execution_graphs(spans)
        findings, costs = analyze_execution_graphs(graphs, self._config.agentops, insights=insights)
        waterfalls = build_waterfalls(graphs)
        dependency_graphs = build_dependency_graphs(graphs)
        recommendations = generate_agentops_recommendations(findings, costs)

        incomplete = sum(1 for g in graphs if g.completeness == TraceCompleteness.INCOMPLETE)
        complete = sum(1 for g in graphs if g.completeness == TraceCompleteness.COMPLETE)
        coverage = AgentOpsCoverageReport(
            traces_observed=len(graphs),
            complete_traces=complete,
            incomplete_traces=incomplete,
            spans_observed=len(spans),
            insights_observed=len(insights),
            fabricated_steps=0,
            notes=notes,
        )
        metrics = {
            "traces_observed": float(len(graphs)),
            "complete_traces": float(complete),
            "incomplete_traces": float(incomplete),
            "spans_observed": float(len(spans)),
            "findings": float(len(findings)),
            "recommendation_count": float(len(recommendations)),
            "fabricated_steps": 0.0,
            "total_estimated_usd": float(
                sum(c.total_estimated_usd or 0.0 for c in costs)
            ),
        }
        has_data = bool(graphs or insights or findings)
        state = snapshot_state(has_data, errors)
        summary = (
            f"AgentOps snapshot with {len(graphs)} traces ({complete} complete, "
            f"{incomplete} incomplete), {len(findings)} findings, "
            f"{len(recommendations)} recommendations. "
            "Missing spans were not fabricated; costs are estimates only."
        )
        if errors:
            summary += f" Partial failures: {len(errors)}."

        snapshot = AgentOpsSnapshot(
            snapshot_id=str(uuid.uuid4()),
            created_at=datetime.now(UTC),
            state=state,
            graphs=graphs,
            findings=findings,
            costs=costs,
            waterfalls=waterfalls,
            dependency_graphs=dependency_graphs,
            recommendations=recommendations,
            coverage=coverage,
            metrics=metrics,
            summary=summary,
            errors=errors,
        )
        if persist:
            self._repository.save_snapshot(snapshot)
        return snapshot
