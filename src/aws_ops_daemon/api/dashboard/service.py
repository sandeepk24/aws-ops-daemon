"""Aggregate lens repositories into dashboard views with live or labeled demo data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aws_ops_daemon.api.dashboard import demo as demo_data
from aws_ops_daemon.api.dashboard.exports import provenance_live
from aws_ops_daemon.api.dashboard.schemas import (
    CostAmount,
    DashboardEnvelope,
    FilterOptionsResponse,
    MissingDataBanner,
    PaginatedTable,
    TableColumn,
    TrendPoint,
    WaterfallSegment,
)
from aws_ops_daemon.api.filters import GlobalFilters, PaginationParams
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.agentops.repository import AgentOpsRepository
from aws_ops_daemon.finops.models import CostBasis, FinOpsSnapshot
from aws_ops_daemon.finops.repository import FinOpsRepository
from aws_ops_daemon.inventory.repository import InventoryRepository
from aws_ops_daemon.latency.repository import LatencyRepository
from aws_ops_daemon.prompts.repository import PromptAnalyticsRepository
from aws_ops_daemon.rag.repository import RagAnalyticsRepository
from aws_ops_daemon.recommendations.engine.context import build_context, merge_lens_metrics
from aws_ops_daemon.recommendations.engine.service import RecommendationEngineService
from aws_ops_daemon.recommendations.outcomes import (
    OptimizationOutcomesRepository,
    plan_outcome_from_finding,
)
from aws_ops_daemon.storage_opt.repository import StorageOptimizationRepository

VIEW_COLUMNS: dict[str, list[TableColumn]] = {
    "graph": [
        TableColumn(key="id", label="Node / edge id", sortable=False),
        TableColumn(key="label", label="Label", sortable=False),
    ],
    "overview": [
        TableColumn(key="period", label="Period"),
        TableColumn(key="actual_usd", label="Actual USD"),
        TableColumn(key="estimated_usd", label="Estimated USD"),
        TableColumn(key="invocations", label="Invocations"),
    ],
    "models": [
        TableColumn(key="model", label="Model"),
        TableColumn(key="actual_usd", label="Actual USD"),
        TableColumn(key="estimated_usd", label="Estimated USD"),
        TableColumn(key="invocations", label="Invocations"),
        TableColumn(key="cost_basis", label="Cost basis"),
    ],
    "applications": [
        TableColumn(key="application", label="Application"),
        TableColumn(key="actual_usd", label="Actual USD"),
        TableColumn(key="estimated_usd", label="Estimated USD"),
        TableColumn(key="environment", label="Environment"),
        TableColumn(key="cost_basis", label="Cost basis"),
    ],
    "users": [
        TableColumn(key="user_fingerprint", label="User fingerprint"),
        TableColumn(key="estimated_usd", label="Estimated USD"),
        TableColumn(key="invocations", label="Invocations"),
        TableColumn(key="cost_basis", label="Cost basis"),
        TableColumn(key="identity_note", label="Identity note"),
    ],
    "prompts": [
        TableColumn(key="template_id", label="Template"),
        TableColumn(key="avg_input_tokens", label="Avg input tokens"),
        TableColumn(key="avg_output_tokens", label="Avg output tokens"),
        TableColumn(key="estimated_usd", label="Estimated USD"),
        TableColumn(key="duplicate_share", label="Duplicate share"),
        TableColumn(key="confidence", label="Confidence"),
    ],
    "agents": [
        TableColumn(key="agent_id", label="Agent"),
        TableColumn(key="executions", label="Executions"),
        TableColumn(key="avg_model_invocations", label="Avg model calls"),
        TableColumn(key="estimated_usd", label="Estimated USD"),
        TableColumn(key="incomplete_traces", label="Incomplete traces"),
        TableColumn(key="cost_basis", label="Cost basis"),
    ],
    "latency": [
        TableColumn(key="model", label="Model"),
        TableColumn(key="p50_ms", label="P50 ms"),
        TableColumn(key="p95_ms", label="P95 ms"),
        TableColumn(key="p99_ms", label="P99 ms"),
        TableColumn(key="error_rate", label="Error rate"),
        TableColumn(key="state", label="State"),
    ],
    "rag": [
        TableColumn(key="knowledge_base_id", label="Knowledge base"),
        TableColumn(key="avg_context_tokens", label="Avg context tokens"),
        TableColumn(key="empty_rate", label="Empty rate"),
        TableColumn(key="estimated_usd", label="Estimated USD"),
        TableColumn(key="cost_basis", label="Cost basis"),
    ],
    "storage": [
        TableColumn(key="resource", label="Resource"),
        TableColumn(key="storage_gb", label="Storage GB"),
        TableColumn(key="reclaimable_gb", label="Reclaimable GB"),
        TableColumn(key="estimated_usd", label="Estimated USD"),
        TableColumn(key="cost_basis", label="Cost basis"),
    ],
    "anomalies": [
        TableColumn(key="anomaly_id", label="Anomaly ID"),
        TableColumn(key="type", label="Type"),
        TableColumn(key="severity", label="Severity"),
        TableColumn(key="actual_usd", label="Actual USD"),
        TableColumn(key="description", label="Description"),
        TableColumn(key="cost_basis", label="Cost basis"),
    ],
    "recommendations": [
        TableColumn(key="finding_id", label="Finding ID"),
        TableColumn(key="severity", label="Severity"),
        TableColumn(key="title", label="Title"),
        TableColumn(key="affected_application", label="Application"),
        TableColumn(key="affected_model", label="Model"),
        TableColumn(key="current_estimated_cost_usd", label="Current spend"),
        TableColumn(key="projected_savings_low", label="Savings low"),
        TableColumn(key="projected_savings_high", label="Savings high"),
        TableColumn(key="confidence", label="Confidence"),
        TableColumn(key="latency_impact", label="Latency impact"),
        TableColumn(key="savings_guaranteed", label="Guaranteed?"),
    ],
    "optimization_tracking": [
        TableColumn(key="outcome_id", label="Outcome ID"),
        TableColumn(key="title", label="Title"),
        TableColumn(key="application", label="Application"),
        TableColumn(key="model_id", label="Model"),
        TableColumn(key="baseline_spend_usd", label="Baseline USD"),
        TableColumn(key="post_spend_usd", label="Post-change USD"),
        TableColumn(key="projected_savings_high", label="Projected high"),
        TableColumn(key="realized_savings_usd", label="Realized USD"),
        TableColumn(key="status", label="Status"),
        TableColumn(key="savings_guaranteed", label="Guaranteed?"),
    ],
    "simulator": [
        TableColumn(key="scenario", label="Scenario"),
        TableColumn(key="baseline_usd", label="Baseline USD"),
        TableColumn(key="projected_savings_low", label="Savings low"),
        TableColumn(key="projected_savings_high", label="Savings high"),
        TableColumn(key="savings_guaranteed", label="Guaranteed?"),
    ],
    "coverage": [
        TableColumn(key="lens", label="Lens"),
        TableColumn(key="state", label="State"),
        TableColumn(key="snapshot", label="Snapshot"),
    ],
    "drilldown": [
        TableColumn(key="id", label="ID"),
        TableColumn(key="label", label="Label"),
        TableColumn(key="actual_usd", label="Actual USD"),
        TableColumn(key="estimated_usd", label="Estimated USD"),
        TableColumn(key="cost_basis", label="Cost basis"),
        TableColumn(key="next_level", label="Next drill-down"),
    ],
}


def _paginate(
    rows: list[dict[str, Any]],
    pagination: PaginationParams,
    columns: list[TableColumn],
) -> PaginatedTable:
    sort_key = pagination.sort_by
    reverse = pagination.sort_dir == "desc"

    def sort_value(row: dict[str, Any]) -> Any:
        value = row.get(sort_key)
        if value is None:
            return "" if not reverse else None
        return value

    try:
        ordered = sorted(rows, key=sort_value, reverse=reverse)
    except TypeError:
        ordered = rows
    start = (pagination.page - 1) * pagination.page_size
    end = start + pagination.page_size
    return PaginatedTable(
        columns=columns,
        rows=ordered[start:end],
        page=pagination.page,
        page_size=pagination.page_size,
        total_rows=len(rows),
        sort_by=pagination.sort_by,
        sort_dir=pagination.sort_dir,
    )


def _filters_dict(filters: GlobalFilters) -> dict[str, Any]:
    return filters.model_dump(mode="json", exclude_none=True)


def _match_filters(row: dict[str, Any], filters: GlobalFilters) -> bool:
    mapping = {
        "account_id": filters.account_id,
        "region": filters.region,
        "environment": filters.environment,
        "application": filters.application,
        "model": filters.model,
        "user_fingerprint": filters.user_fingerprint,
    }
    for key, expected in mapping.items():
        if expected is None:
            continue
        observed = row.get(key)
        if observed is None:
            continue
        if str(observed) != expected:
            return False
    return True


class DashboardService:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.db_path: Path = config.storage.sqlite_path

    def use_demo(self, filters: GlobalFilters) -> bool:
        return bool(self.config.api.demo_mode or filters.demo)

    def filter_options(self, filters: GlobalFilters) -> FilterOptionsResponse:
        if self.use_demo(filters):
            opts = demo_data.demo_filter_options()
            return FilterOptionsResponse(provenance=demo_data.DEMO_PROVENANCE, **opts)

        accounts = [a.account_id for a in self.config.aws.accounts if a.enabled]
        regions = sorted(
            {r for a in self.config.aws.accounts if a.enabled for r in a.regions}
        )
        return FilterOptionsResponse(
            accounts=accounts,
            regions=regions or [self.config.aws.default_region],
            environments=["prod", "staging", "dev", "unspecified"],
            applications=[],
            models=[],
            user_fingerprints=[],
            provenance=provenance_live(
                ["Filter options derived from config; application/model lists fill from snapshots."]
            ),
        )

    def _latest_finops(self) -> FinOpsSnapshot | None:
        repo = FinOpsRepository(self.db_path)
        repo.initialize()
        summary = repo.latest_summary()
        if summary is None:
            return None
        return repo.get_snapshot(str(summary["snapshot_id"]))

    def _summary_metrics(self, repo: Any) -> dict[str, float]:
        repo.initialize()
        summary = repo.latest_summary()
        if summary is None:
            return {}
        raw = summary.get("metrics") or {}
        if not isinstance(raw, dict):
            return {}
        out: dict[str, float] = {}
        for key, value in raw.items():
            if isinstance(value, (int, float)):
                out[str(key)] = float(value)
        return out

    def _collect_cross_lens_metrics(self) -> tuple[dict[str, float], dict[str, str]]:
        """Merge latest numeric metrics and string labels across Bedrock lenses."""
        finops = self._latest_finops()
        finops_metrics = (
            {k: float(v) for k, v in finops.metrics.items() if isinstance(v, (int, float))}
            if finops is not None
            else {}
        )
        prompt_repo = PromptAnalyticsRepository(self.db_path)
        rag_repo = RagAnalyticsRepository(self.db_path)
        latency_repo = LatencyRepository(self.db_path)
        agent_repo = AgentOpsRepository(self.db_path)
        storage_repo = StorageOptimizationRepository(self.db_path)
        metrics = merge_lens_metrics(
            finops_metrics,
            self._summary_metrics(prompt_repo),
            self._summary_metrics(rag_repo),
            self._summary_metrics(latency_repo),
            self._summary_metrics(agent_repo),
            self._summary_metrics(storage_repo),
        )
        labels: dict[str, str] = {}
        if finops is not None:
            for key in ("top_application", "top_model", "measurement_period"):
                value = finops.metrics.get(key) if hasattr(finops, "metrics") else None
                # Dimensional labels may live on snapshot attributes/notes; keep string-only.
                if isinstance(value, str) and value:
                    labels[key] = value
            for item in finops.line_items:
                if item.application and "top_application" not in labels:
                    labels["top_application"] = item.application
                if item.model and "top_model" not in labels:
                    labels["top_model"] = item.model
        prompt_summary = prompt_repo.latest_summary()
        if prompt_summary is not None:
            snap = prompt_repo.get_snapshot(str(prompt_summary["snapshot_id"]))
            if snap is not None:
                for key, value in (snap.labels or {}).items():
                    if isinstance(value, str) and value:
                        labels.setdefault(str(key), value)
        outcomes = OptimizationOutcomesRepository(self.db_path)
        outcomes.initialize()
        metrics.update(outcomes.summary_metrics())
        return metrics, labels

    def _recommendation_allocated_savings(
        self,
        metrics: dict[str, float],
        labels: dict[str, str],
        filters: GlobalFilters,
    ) -> float | None:
        if not metrics:
            return None
        engine = RecommendationEngineService(settings=self.config.recommendation_engine)
        report = engine.evaluate(
            build_context(
                metrics=metrics,
                labels=labels,
                account_id=filters.account_id,
                environment=filters.environment,
            ),
            include_what_if=False,
        )
        return report.total_allocated_savings_usd

    def _envelope(
        self,
        *,
        view: str,
        title: str,
        filters: GlobalFilters,
        pagination: PaginationParams,
        rows: list[dict[str, Any]],
        kpis: list[CostAmount],
        trends: list[TrendPoint] | None = None,
        waterfalls: list[list[WaterfallSegment]] | None = None,
        comparisons: list[dict[str, Any]] | None = None,
        graph: dict[str, Any] | None = None,
        details: dict[str, Any] | None = None,
        missing: MissingDataBanner | None = None,
        notes: list[str] | None = None,
        demo: bool = False,
    ) -> DashboardEnvelope:
        filtered = [row for row in rows if _match_filters(row, filters)]
        columns = VIEW_COLUMNS.get(view, VIEW_COLUMNS["overview"])
        return DashboardEnvelope(
            view=view,
            title=title,
            provenance=demo_data.DEMO_PROVENANCE if demo else provenance_live(),
            missing=missing,
            filters_applied=_filters_dict(filters),
            kpis=kpis,
            trends=trends or [],
            table=_paginate(filtered, pagination, columns),
            waterfalls=waterfalls or [],
            comparisons=comparisons or [],
            graph=graph,
            details=details or {},
            notes=notes or [],
        )

    def overview(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            rows = [
                {
                    "period": t.period,
                    "actual_usd": t.actual_usd,
                    "estimated_usd": t.estimated_usd,
                    "invocations": t.invocations,
                    "next_level": "model",
                    "id": t.period,
                    "label": t.period,
                }
                for t in demo_data.demo_trends()
            ]
            return self._envelope(
                view="overview",
                title="Bedrock Cost Overview",
                filters=filters,
                pagination=pagination,
                rows=rows,
                kpis=[
                    *demo_data.demo_kpis_overview(),
                    CostAmount(amount_usd=0.42, basis="estimated", label="Cache hit rate (0-1)"),
                    CostAmount(amount_usd=450.0, basis="estimated", label="Estimated RAG context spend"),
                ],
                trends=demo_data.demo_trends(),
                comparisons=[
                    {"label": "actual_vs_estimated", "actual_usd": 5800.0, "estimated_usd": 5710.0}
                ],
                missing=demo_data.demo_missing_partial(),
                details={
                    "landing": "bedrock",
                    "priority_panels": [
                        "total_bedrock_spend",
                        "trends",
                        "models",
                        "applications",
                        "users",
                        "prompts",
                        "tokens",
                        "cache",
                        "latency",
                        "rag",
                        "anomalies",
                        "optimization_opportunities",
                    ],
                },
                notes=[
                    "SYNTHETIC DEMO DATA — not from your AWS account",
                    "Bedrock is the primary landing lens; AgentCore/S3/vector remain available under secondary navigation.",
                ],
                demo=True,
            )

        snapshot = self._latest_finops()
        metrics, labels = self._collect_cross_lens_metrics()
        if snapshot is None and not metrics:
            return self._envelope(
                view="overview",
                title="Bedrock Cost Overview",
                filters=filters,
                pagination=pagination,
                rows=[],
                kpis=[CostAmount(amount_usd=None, basis="missing", label="No Bedrock FinOps snapshot")],
                missing=MissingDataBanner(
                    state="MISSING",
                    message="No FinOps snapshots persisted. Run analyze-finops or enable demo mode.",
                ),
            )

        actual = 0.0
        estimated = 0.0
        by_period: dict[str, dict[str, float]] = {}
        state = "MISSING"
        summary = "No FinOps snapshot"
        snapshot_id = None
        if snapshot is not None:
            actual = sum(i.amount_usd for i in snapshot.line_items if i.basis == CostBasis.ACTUAL)
            estimated = sum(
                i.amount_usd for i in snapshot.line_items if i.basis == CostBasis.ESTIMATED
            )
            for item in snapshot.line_items:
                key = item.period_start.isoformat()[:7]
                bucket = by_period.setdefault(key, {"actual_usd": 0.0, "estimated_usd": 0.0})
                if item.basis == CostBasis.ACTUAL:
                    bucket["actual_usd"] += item.amount_usd
                elif item.basis == CostBasis.ESTIMATED:
                    bucket["estimated_usd"] += item.amount_usd
            state = snapshot.state.value
            summary = snapshot.summary
            snapshot_id = snapshot.snapshot_id

        rows = [
            {
                "period": period,
                "actual_usd": vals["actual_usd"],
                "estimated_usd": vals["estimated_usd"],
                "invocations": None,
                "id": period,
                "label": period,
                "next_level": "model",
            }
            for period, vals in sorted(by_period.items())
        ]
        trends = [
            TrendPoint(
                period=str(r["period"]),
                actual_usd=r["actual_usd"],
                estimated_usd=r["estimated_usd"],
            )
            for r in rows
        ]
        projected = metrics.get("projected_token_savings_high")
        if "optimization_opportunities_usd" in metrics:
            projected = metrics["optimization_opportunities_usd"]
        # Prefer recommendation allocated savings when available.
        engine_projected = self._recommendation_allocated_savings(metrics, labels, filters)
        if engine_projected is not None:
            projected = engine_projected

        kpis = [
            CostAmount(amount_usd=actual if snapshot else None, basis="actual", label="Total Bedrock expenditure (actual CE/CUR)"),
            CostAmount(
                amount_usd=estimated if snapshot else metrics.get("estimated_spend_usd"),
                basis="estimated",
                label="Estimated Bedrock / token spend",
            ),
            CostAmount(
                amount_usd=metrics.get("estimated_input_token_spend_usd"),
                basis="estimated",
                label="Input token spend (estimated)",
            ),
            CostAmount(
                amount_usd=metrics.get("estimated_output_token_spend_usd"),
                basis="estimated",
                label="Output token spend (estimated)",
            ),
            CostAmount(
                amount_usd=metrics.get("cache_hit_rate"),
                basis="estimated",
                label="Prompt cache hit rate (0-1)",
            ),
            CostAmount(
                amount_usd=metrics.get("global_latency_p95_ms"),
                basis="estimated",
                label="Model latency P95 (ms)",
            ),
            CostAmount(
                amount_usd=metrics.get("estimated_rag_context_spend_usd"),
                basis="estimated",
                label="Knowledge Base / RAG expenditure (estimated)",
            ),
            CostAmount(
                amount_usd=float(snapshot.metrics.get("anomaly_count", 0.0)) if snapshot else metrics.get("anomaly_count"),
                basis="actual",
                label="Top cost anomalies (count)",
            ),
            CostAmount(
                amount_usd=projected,
                basis="projected",
                label="Estimated optimization opportunities (not guaranteed)",
            ),
        ]
        return self._envelope(
            view="overview",
            title="Bedrock Cost Overview",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=kpis,
            trends=trends,
            comparisons=[{"label": "actual_vs_estimated", "actual_usd": actual, "estimated_usd": estimated}],
            missing=MissingDataBanner(state=state, message=summary),
            details={
                "snapshot_id": snapshot_id,
                "landing": "bedrock",
                "avg_input_tokens": metrics.get("avg_input_tokens"),
                "avg_output_tokens": metrics.get("avg_output_tokens"),
                "avg_retrieved_context_tokens": metrics.get("avg_retrieved_context_tokens"),
                "top_application": labels.get("top_application"),
                "top_model": labels.get("top_model"),
                "top_prompt_template": labels.get("top_prompt_template"),
                "deep_links": {
                    "models": "/models",
                    "applications": "/applications",
                    "users": "/users",
                    "prompts": "/prompts",
                    "rag": "/rag",
                    "anomalies": "/anomalies",
                    "recommendations": "/recommendations",
                    "optimization_tracking": "/optimization-tracking",
                },
            },
            notes=[
                "Bedrock is the primary landing lens. AgentCore, S3, and vector storage remain available under secondary navigation.",
                "Projected optimization opportunities are never guaranteed and remediations are never auto-applied.",
            ],
        )

    def models(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="models",
                title="Model Cost Explorer",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("models"),
                kpis=demo_data.demo_kpis_overview()[:2],
                trends=demo_data.demo_trends(),
                notes=["SYNTHETIC DEMO DATA — not from your AWS account"],
                demo=True,
            )
        snapshot = self._latest_finops()
        if snapshot is None:
            return self._missing_view("models", "Model Cost Explorer", filters, pagination)
        latency_repo = LatencyRepository(self.db_path)
        latency_repo.initialize()
        latency_summary = latency_repo.latest_summary()
        rates = []
        if latency_summary:
            latency_snap = latency_repo.get_snapshot(str(latency_summary["snapshot_id"]))
            if latency_snap is not None:
                rates = list(latency_snap.rates)
        from aws_ops_daemon.analytics.model_optimization import join_model_cost_and_latency

        rows = join_model_cost_and_latency(finops=snapshot, rates=rates)
        metrics = snapshot.metrics
        return self._envelope(
            view="models",
            title="Model Cost Explorer",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[
                CostAmount(
                    amount_usd=sum(r["actual_usd"] or 0 for r in rows),
                    basis="actual",
                    label="Actual by model",
                ),
                CostAmount(
                    amount_usd=float(metrics["premium_model_spend_share"])
                    if "premium_model_spend_share" in metrics
                    else None,
                    basis="actual",
                    label="Premium model spend share (0-1)",
                ),
            ],
            missing=MissingDataBanner(state=snapshot.state.value, message=snapshot.summary),
            details={
                "usage_mode_on_demand_usd": metrics.get("usage_mode_on_demand_usd"),
                "usage_mode_batch_usd": metrics.get("usage_mode_batch_usd"),
                "usage_mode_provisioned_usd": metrics.get("usage_mode_provisioned_usd"),
                "growth_volume_effect_usd": metrics.get("growth_volume_effect_usd"),
                "growth_price_effect_usd": metrics.get("growth_price_effect_usd"),
                "growth_mix_effect_usd": metrics.get("growth_mix_effect_usd"),
                "labels": (snapshot.dedup_report or {}).get("labels"),
            },
            notes=[
                "Measured (actual/allocated), estimated, and unattributed costs are labeled separately.",
                "expensive_model_simple_workload_candidate is a heuristic review flag, not auto-remediation.",
            ],
        )

    def applications(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="applications",
                title="Application Analytics",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("applications"),
                kpis=demo_data.demo_kpis_overview()[:2],
                notes=["SYNTHETIC DEMO DATA — not from your AWS account"],
                demo=True,
            )
        snapshot = self._latest_finops()
        if snapshot is None:
            return self._missing_view("applications", "Application Analytics", filters, pagination)
        agg: dict[str, dict[str, Any]] = {}
        for item in snapshot.line_items:
            app = item.application or item.cost_allocation_tags.get("Application") or "unattributed"
            env = item.cost_allocation_tags.get("Environment") or "unspecified"
            key = f"{app}|{env}"
            bucket = agg.setdefault(
                key,
                {
                    "application": app,
                    "environment": env,
                    "actual_usd": 0.0,
                    "estimated_usd": 0.0,
                },
            )
            if item.basis == CostBasis.ACTUAL:
                bucket["actual_usd"] += item.amount_usd
            elif item.basis == CostBasis.ESTIMATED:
                bucket["estimated_usd"] += item.amount_usd
        rows = [
            {
                **bucket,
                "cost_basis": "actual" if bucket["actual_usd"] else "estimated",
            }
            for bucket in agg.values()
        ]
        return self._envelope(
            view="applications",
            title="Application Analytics",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[
                CostAmount(
                    amount_usd=sum(r["actual_usd"] for r in rows),
                    basis="actual",
                    label="Actual by application",
                )
            ],
            missing=MissingDataBanner(state=snapshot.state.value, message=snapshot.summary),
        )

    def users(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="users",
                title="User Analytics",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("users"),
                kpis=[
                    CostAmount(amount_usd=1840.0, basis="estimated", label="Estimated by fingerprint")
                ],
                notes=[
                    "SYNTHETIC DEMO DATA — not from your AWS account",
                    "User identities are pseudonymous HMAC fingerprints only.",
                ],
                demo=True,
            )
        repo = PromptAnalyticsRepository(self.db_path)
        repo.initialize()
        summary = repo.latest_summary()
        if summary is None:
            return self._missing_view(
                "users",
                "User Analytics",
                filters,
                pagination,
                message="No prompt analytics snapshots for user fingerprints.",
            )
        metrics = summary.get("metrics") if isinstance(summary.get("metrics"), dict) else {}
        snap = repo.get_snapshot(str(summary["snapshot_id"]))
        rows: list[dict[str, Any]] = []
        if snap is not None:
            for spender in snap.expensive_users:
                rows.append(
                    {
                        "row_kind": "expensive_user",
                        "user_fingerprint": spender.subject,
                        "principal_kind": (
                            spender.principal_kind.value if spender.principal_kind else None
                        ),
                        "estimated_usd": spender.total_estimated_usd,
                        "invocations": spender.invocation_count,
                        "total_tokens": spender.total_tokens,
                        "avg_model_calls_per_session": spender.avg_model_calls_per_session,
                        "abnormal_consumption": bool(
                            spender.evidence.get("abnormal_consumption")
                        ),
                        "identity_inference": spender.identity_inference,
                        "cost_basis": "estimated",
                    }
                )
        if not rows:
            rows = [
                {
                    "user_fingerprint": "see-prompt-snapshot",
                    "estimated_usd": float(metrics.get("estimated_spend_usd", 0.0) or 0.0)
                    if metrics.get("estimated_spend_usd") is not None
                    else None,
                    "invocations": float(metrics.get("records_parsed", 0.0)),
                    "cost_basis": "estimated",
                    "identity_note": (
                        "Drill into prompt analytics for fingerprint breakdowns; "
                        "raw IAM users are never inferred from shared roles."
                    ),
                }
            ]
        return self._envelope(
            view="users",
            title="User Analytics",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[
                CostAmount(
                    amount_usd=float(metrics["expensive_user_findings"])
                    if "expensive_user_findings" in metrics
                    else None,
                    basis="estimated",
                    label="Expensive user fingerprint findings",
                )
            ],
            missing=MissingDataBanner(state=str(summary["state"]), message=str(summary["summary"])),
            notes=["Individual users are never inferred from shared IAM roles."],
        )

    def prompts(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="prompts",
                title="Prompt Analytics",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("prompts"),
                kpis=[
                    CostAmount(amount_usd=1300.0, basis="estimated", label="Estimated prompt spend")
                ],
                notes=["SYNTHETIC DEMO DATA — restricted view still labels demo rows."],
                demo=True,
            )
        repo = PromptAnalyticsRepository(self.db_path)
        repo.initialize()
        summary = repo.latest_summary()
        if summary is None:
            return self._missing_view("prompts", "Prompt Analytics", filters, pagination)
        metrics = summary["metrics"] if isinstance(summary["metrics"], dict) else {}
        snap = repo.get_snapshot(str(summary["snapshot_id"]))
        rows: list[dict[str, Any]] = []
        if snap is not None:
            for finding in snap.expensive_prompts:
                rows.append(
                    {
                        "row_kind": "expensive_prompt",
                        "finding_id": finding.finding_id,
                        "template_id": (
                            finding.prompt_template_id
                            or finding.prompt_template_fingerprint
                            or finding.finding_id
                        ),
                        "model_id": finding.model_id,
                        "application": finding.application,
                        "estimated_usd": finding.total_estimated_usd,
                        "input_tokens": finding.total_input_tokens,
                        "output_tokens": finding.total_output_tokens,
                        "invocation_count": finding.invocation_count,
                        "estimated_token_savings_low": finding.estimated_token_savings_low,
                        "estimated_token_savings_high": finding.estimated_token_savings_high,
                        "cost_basis": "estimated",
                    }
                )
            for spender in snap.expensive_applications:
                rows.append(
                    {
                        "row_kind": "expensive_application",
                        "application": spender.subject,
                        "estimated_usd": spender.total_estimated_usd,
                        "invocation_count": spender.invocation_count,
                        "total_tokens": spender.total_tokens,
                        "avg_model_calls_per_session": spender.avg_model_calls_per_session,
                        "cost_basis": "estimated",
                    }
                )
            for finding in snap.duplicates:
                rows.append(
                    {
                        "row_kind": "duplicate",
                        "finding_id": finding.finding_id,
                        "template_id": finding.fingerprint,
                        "fingerprint_kind": finding.fingerprint_kind,
                        "occurrence_count": finding.occurrence_count,
                        "model_id": finding.model_id,
                        "application": finding.application,
                        "cost_basis": "estimated",
                    }
                )
            for finding in snap.context_bloat:
                rows.append(
                    {
                        "row_kind": "context_bloat",
                        "finding_id": finding.finding_id,
                        "template_id": finding.subject,
                        "bloat_type": finding.bloat_type,
                        "value": finding.value,
                        "threshold": finding.threshold,
                        "cost_basis": "estimated",
                    }
                )
            for corr in snap.correlations:
                rows.append(
                    {
                        "row_kind": "correlation",
                        "finding_id": corr.finding_id,
                        "driver": corr.driver,
                        "outcome": corr.outcome,
                        "coefficient": corr.coefficient,
                        "sample_size": corr.sample_size,
                        "interpretation": corr.interpretation,
                        "status": corr.status.value,
                    }
                )
            for rec in snap.optimization_recommendations:
                rows.append(
                    {
                        "row_kind": "optimization",
                        "recommendation_id": rec.recommendation_id,
                        "category": rec.category,
                        "title": rec.title,
                        "subject": rec.subject,
                        "application": rec.application,
                        "estimated_token_savings_low": rec.estimated_token_savings_low,
                        "estimated_token_savings_high": rec.estimated_token_savings_high,
                        "estimated_usd_savings_low": rec.estimated_usd_savings_low,
                        "estimated_usd_savings_high": rec.estimated_usd_savings_high,
                        "savings_guaranteed": False,
                        "confidence": rec.confidence,
                    }
                )
        if not rows:
            rows = [
                {
                    "row_kind": "aggregate",
                    "template_id": "aggregate",
                    "avg_input_tokens": metrics.get("avg_input_tokens"),
                    "avg_output_tokens": metrics.get("avg_output_tokens"),
                    "estimated_usd": metrics.get("estimated_spend_usd"),
                    "cache_hit_rate": metrics.get("cache_hit_rate"),
                    "cost_basis": "estimated",
                }
            ]
        return self._envelope(
            view="prompts",
            title="Prompt Analytics",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[
                CostAmount(
                    amount_usd=float(metrics["expensive_prompt_findings"])
                    if "expensive_prompt_findings" in metrics
                    else None,
                    basis="estimated",
                    label="Expensive prompt findings",
                ),
                CostAmount(
                    amount_usd=float(metrics["cache_hit_rate"])
                    if "cache_hit_rate" in metrics
                    else None,
                    basis="estimated",
                    label="Cache hit rate (0-1)",
                ),
                CostAmount(
                    amount_usd=float(metrics["projected_token_savings_high"])
                    if "projected_token_savings_high" in metrics
                    else None,
                    basis="estimated",
                    label="Projected token savings high (not guaranteed)",
                ),
            ],
            missing=MissingDataBanner(state=str(summary["state"]), message=str(summary["summary"])),
            details={
                "snapshot_id": summary["snapshot_id"],
                "avg_input_tokens": metrics.get("avg_input_tokens"),
                "cache_hit_rate": metrics.get("cache_hit_rate"),
                "cache_eligible_input_tokens": metrics.get("cache_eligible_input_tokens"),
                "distinct_sessions": metrics.get("distinct_sessions"),
                "distinct_prompt_templates": metrics.get("distinct_prompt_templates"),
                "optimization_recommendations": metrics.get("optimization_recommendations"),
                "labels": snap.labels if snap is not None else {},
            },
            notes=[
                "Raw prompts are not returned by this API.",
                "Component token shares are estimated from measured input tokens; savings are not guaranteed.",
                "Individual users are never inferred from shared IAM roles.",
            ],
        )

    def agents(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="agents",
                title="Agent Execution Analytics",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("agents"),
                kpis=[
                    CostAmount(amount_usd=1170.0, basis="estimated", label="Estimated agent spend")
                ],
                waterfalls=[demo_data.demo_waterfall()],
                notes=["SYNTHETIC DEMO DATA — not from your AWS account"],
                demo=True,
            )
        repo = AgentOpsRepository(self.db_path)
        repo.initialize()
        summary = repo.latest_summary()
        if summary is None:
            return self._missing_view("agents", "Agent Execution Analytics", filters, pagination)
        snap = repo.get_snapshot(str(summary["snapshot_id"]))
        rows: list[dict[str, Any]] = []
        waterfalls: list[list[WaterfallSegment]] = []
        if snap:
            for cost in snap.costs:
                rows.append(
                    {
                        "agent_id": cost.trace_id,
                        "executions": 1,
                        "avg_model_invocations": cost.iteration_count,
                        "estimated_usd": cost.total_estimated_usd,
                        "incomplete_traces": 0,
                        "cost_basis": "estimated",
                    }
                )
            for waterfall in snap.waterfalls[:5]:
                segments = [
                    WaterfallSegment(
                        name=str(span.name),
                        start_ms=float(span.offset_ms),
                        duration_ms=float(span.duration_ms),
                        category=str(span.kind.value if hasattr(span.kind, "value") else span.kind),
                    )
                    for span in waterfall.spans
                ]
                if segments:
                    waterfalls.append(segments)
        metrics = summary["metrics"] if isinstance(summary["metrics"], dict) else {}
        return self._envelope(
            view="agents",
            title="Agent Execution Analytics",
            filters=filters,
            pagination=pagination,
            rows=rows
            or [
                {
                    "agent_id": "aggregate",
                    "executions": metrics.get("traces_observed"),
                    "avg_model_invocations": metrics.get("avg_model_invocations_per_execution"),
                    "estimated_usd": metrics.get("estimated_agent_spend_usd"),
                    "incomplete_traces": metrics.get("incomplete_traces"),
                    "cost_basis": "estimated",
                }
            ],
            kpis=[
                CostAmount(
                    amount_usd=float(metrics["estimated_agent_spend_usd"])
                    if "estimated_agent_spend_usd" in metrics
                    else None,
                    basis="estimated",
                    label="Estimated agent spend (excluded from FinOps actuals)",
                )
            ],
            waterfalls=waterfalls or [],
            missing=MissingDataBanner(state=str(summary["state"]), message=str(summary["summary"])),
            notes=["AgentCore/OTel costs are estimates only and do not enter FinOps actual totals."],
        )

    def latency(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="latency",
                title="Latency and Performance",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("latency"),
                kpis=[CostAmount(amount_usd=2100.0, basis="actual", label="P95 latency (ms proxy KPI)")],
                waterfalls=[demo_data.demo_waterfall()],
                notes=["SYNTHETIC DEMO DATA — not from your AWS account"],
                demo=True,
            )
        repo = LatencyRepository(self.db_path)
        repo.initialize()
        summary = repo.latest_summary()
        if summary is None:
            return self._missing_view("latency", "Latency and Performance", filters, pagination)
        metrics = summary["metrics"] if isinstance(summary["metrics"], dict) else {}
        snap = repo.get_snapshot(str(summary["snapshot_id"]))
        rows: list[dict[str, Any]] = []
        if snap is not None:
            for rate in snap.rates:
                rows.append(
                    {
                        "model": rate.model_id or rate.grain_key,
                        "application": rate.application,
                        "p50_ms": rate.latency_p50_ms,
                        "p95_ms": rate.latency_p95_ms,
                        "p99_ms": rate.latency_p99_ms,
                        "error_rate": rate.error_rate,
                        "throttle_rate": rate.throttle_rate,
                        "throughput_tps": rate.output_tokens_per_second,
                        "invocations": rate.invocations,
                        "state": rate.status.value,
                    }
                )
        if not rows:
            rows = [
                {
                    "model": "aggregate",
                    "p50_ms": metrics.get("p50_ms"),
                    "p95_ms": metrics.get("p95_ms"),
                    "p99_ms": metrics.get("p99_ms"),
                    "error_rate": metrics.get("error_rate"),
                    "state": summary["state"],
                }
            ]
        return self._envelope(
            view="latency",
            title="Latency and Performance",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[],
            missing=MissingDataBanner(state=str(summary["state"]), message=str(summary["summary"])),
            details={
                "p95_ms": metrics.get("p95_ms") or metrics.get("global_latency_p95_ms"),
                "p50_ms": metrics.get("p50_ms"),
                "p99_ms": metrics.get("p99_ms"),
                "unit": "milliseconds",
                "note": "Latency percentiles are not USD costs and are never labeled as dollar amounts.",
                "correlation_count": len(snap.correlations) if snap is not None else 0,
            },
            notes=[
                "Percentiles are never fabricated by averaging series percentiles.",
                "Latency KPIs are reported in details as milliseconds, not CostAmount USD fields.",
            ],
        )

    def rag(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="rag",
                title="Knowledge Base and RAG Analytics",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("rag"),
                kpis=[CostAmount(amount_usd=450.0, basis="estimated", label="Estimated RAG context spend")],
                notes=["SYNTHETIC DEMO DATA — not from your AWS account"],
                demo=True,
            )
        repo = RagAnalyticsRepository(self.db_path)
        repo.initialize()
        summary = repo.latest_summary()
        if summary is None:
            return self._missing_view(
                "rag", "Knowledge Base and RAG Analytics", filters, pagination
            )
        metrics = summary["metrics"] if isinstance(summary["metrics"], dict) else {}
        snap = repo.get_snapshot(str(summary["snapshot_id"]))
        rows: list[dict[str, Any]] = []
        if snap is not None:
            for attr in snap.kb_cost_attributions:
                rows.append(
                    {
                        "row_kind": "kb_cost",
                        "knowledge_base_id": attr.knowledge_base_id,
                        "embedding_model_id": attr.embedding_model_id,
                        "avg_context_tokens": attr.avg_rag_context_tokens,
                        "retrieval_requests": attr.retrieval_requests,
                        "embedding_units": attr.embedding_units,
                        "estimated_usd": attr.total_attributed_estimated_usd
                        or attr.rag_context_estimated_usd,
                        "rag_context_usd": attr.rag_context_estimated_usd,
                        "chunking_strategy": attr.chunking_strategy,
                        "chunk_max_tokens": attr.chunk_max_tokens,
                        "attribution_status": attr.attribution_status.value,
                        "cost_basis": "estimated",
                    }
                )
            for driver in snap.spend_drivers:
                rows.append(
                    {
                        "row_kind": "spend_driver",
                        "knowledge_base_id": driver.knowledge_base_id,
                        "driver": driver.driver,
                        "contribution_share": driver.contribution_share,
                        "confidence": driver.confidence,
                        "summary": driver.summary,
                        "cost_basis": "estimated",
                    }
                )
            for rec in snap.recommendations:
                rows.append(
                    {
                        "row_kind": "recommendation",
                        "recommendation_id": rec.recommendation_id,
                        "category": rec.category,
                        "title": rec.title,
                        "confidence": rec.confidence,
                        "projected_token_savings_high": rec.projected_token_savings_high,
                        "projected_usd_savings_high": rec.projected_usd_savings_high,
                        "savings_guaranteed": False,
                    }
                )
        if not rows:
            rows = [
                {
                    "knowledge_base_id": "aggregate",
                    "avg_context_tokens": metrics.get("avg_retrieved_context_tokens"),
                    "empty_rate": metrics.get("empty_retrieval_rate"),
                    "estimated_usd": metrics.get("estimated_rag_context_spend_usd"),
                    "cost_basis": "estimated",
                }
            ]
        return self._envelope(
            view="rag",
            title="Knowledge Base and RAG Analytics",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[
                CostAmount(
                    amount_usd=float(metrics["knowledge_bases"])
                    if "knowledge_bases" in metrics
                    else None,
                    basis="actual",
                    label="Knowledge bases discovered",
                ),
                CostAmount(
                    amount_usd=float(metrics["estimated_rag_context_spend_usd"])
                    if "estimated_rag_context_spend_usd" in metrics
                    else None,
                    basis="estimated",
                    label="Estimated RAG context spend",
                ),
            ],
            missing=MissingDataBanner(state=str(summary["state"]), message=str(summary["summary"])),
            details={
                "avg_retrieved_context_tokens": metrics.get("avg_retrieved_context_tokens"),
                "avg_top_k": metrics.get("avg_top_k"),
                "avg_retrieval_latency_ms": metrics.get("avg_retrieval_latency_ms"),
                "spend_driver_findings": metrics.get("spend_driver_findings"),
                "labels": snap.labels if snap is not None else {},
            },
            notes=[
                "Never initiates ingestion, KB mutations, confidential downloads, or model invocations.",
                "Projected savings are not guaranteed; embedding/storage USD stay MISSING without verified rates.",
            ],
        )

    def storage(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="storage",
                title="S3 and Vector Storage",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("storage"),
                kpis=[CostAmount(amount_usd=298.0, basis="estimated", label="Estimated storage spend")],
                notes=["SYNTHETIC DEMO DATA — not from your AWS account"],
                demo=True,
            )
        repo = StorageOptimizationRepository(self.db_path)
        repo.initialize()
        summary = repo.latest_summary()
        if summary is None:
            return self._missing_view("storage", "S3 and Vector Storage", filters, pagination)
        metrics = summary["metrics"] if isinstance(summary["metrics"], dict) else {}
        snap = repo.get_snapshot(str(summary["snapshot_id"]))
        rows: list[dict[str, Any]] = []
        if snap is not None:
            for attr in snap.kb_storage_attributions:
                rows.append(
                    {
                        "row_kind": "kb_storage",
                        "resource": attr.knowledge_base_id,
                        "knowledge_base_id": attr.knowledge_base_id,
                        "storage_gb": (
                            ((attr.associated_s3_bytes or 0) + (attr.associated_vector_bytes or 0))
                            / (1024.0**3)
                            if (attr.associated_s3_bytes or attr.associated_vector_bytes)
                            else None
                        ),
                        "s3_bytes": attr.associated_s3_bytes,
                        "vector_bytes": attr.associated_vector_bytes,
                        "estimated_usd": attr.estimated_storage_usd,
                        "cost_status": attr.cost_status.value,
                        "cost_basis": "estimated",
                    }
                )
            for finding in snap.overlaps:
                rows.append(
                    {
                        "row_kind": "overlap",
                        "resource": finding.finding_id,
                        "knowledge_base_ids": finding.knowledge_base_ids,
                        "shared_bucket": finding.shared_bucket,
                        "shared_vector_backend_id": finding.shared_vector_backend_id,
                        "summary": finding.summary,
                        "confidence": finding.confidence,
                    }
                )
        if not rows:
            rows = [
                {
                    "resource": "aggregate",
                    "storage_gb": metrics.get("total_storage_gb") or metrics.get("vector_storage_gb"),
                    "reclaimable_gb": metrics.get("reclaimable_storage_gb"),
                    "estimated_usd": metrics.get("estimated_reclaimable_storage_spend_usd"),
                    "cost_basis": "estimated",
                }
            ]
        return self._envelope(
            view="storage",
            title="S3 and Vector Storage",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[
                CostAmount(
                    amount_usd=float(metrics["reclaimable_storage_gb"])
                    if "reclaimable_storage_gb" in metrics
                    else None,
                    basis="estimated",
                    label="Reclaimable GB (estimate)",
                ),
                CostAmount(
                    amount_usd=float(metrics["vector_storage_gb"])
                    if "vector_storage_gb" in metrics
                    else None,
                    basis="estimated",
                    label="Vector storage GB",
                ),
            ],
            missing=MissingDataBanner(state=str(summary["state"]), message=str(summary["summary"])),
            details={
                "overlap_findings": metrics.get("overlap_findings"),
                "kb_storage_attribution_rows": metrics.get("kb_storage_attribution_rows"),
                "labels": snap.labels if snap is not None else {},
            },
            notes=[
                "Never classify unused objects from LastModified alone.",
                "Storage USD withheld without verified Pricing/CUR rates.",
            ],
        )

    def anomalies(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            rows = []
            for row in demo_data.demo_table_rows("anomalies"):
                rows.append(
                    {
                        **row,
                        "id": row.get("anomaly_id") or row.get("type"),
                        "label": row.get("description") or row.get("type"),
                        "next_level": "model",
                        "drilldown_model": "/drilldown?level=model",
                        "drilldown_application": "/drilldown?level=application",
                        "drilldown_user": "/drilldown?level=user",
                        "drilldown_invocation": "/drilldown?level=invocation",
                    }
                )
            return self._envelope(
                view="anomalies",
                title="Cost Anomalies",
                filters=filters,
                pagination=pagination,
                rows=rows,
                kpis=[CostAmount(amount_usd=4400.0, basis="actual", label="Anomaly-linked actual spend")],
                notes=[
                    "SYNTHETIC DEMO DATA — not from your AWS account",
                    "Drill from anomalies into models, applications, users, or invocations when telemetry permits.",
                ],
                demo=True,
            )
        snapshot = self._latest_finops()
        if snapshot is None:
            return self._missing_view("anomalies", "Cost Anomalies", filters, pagination)
        rows = []
        for a in snapshot.anomalies:
            next_level = "model"
            message = (a.message or "").lower()
            if "application" in message or "app" in (a.anomaly_type or "").lower():
                next_level = "application"
            elif "user" in message or "principal" in message:
                next_level = "user"
            rows.append(
                {
                    "anomaly_id": a.anomaly_id,
                    "id": a.anomaly_id,
                    "label": a.message,
                    "type": a.anomaly_type,
                    "severity": a.severity,
                    "actual_usd": a.amount_usd,
                    "description": a.message,
                    "cost_basis": "actual",
                    "next_level": next_level,
                    "drilldown_model": "/drilldown?level=model",
                    "drilldown_application": "/drilldown?level=application",
                    "drilldown_user": "/drilldown?level=user",
                    "drilldown_invocation": "/drilldown?level=invocation",
                }
            )
        return self._envelope(
            view="anomalies",
            title="Cost Anomalies",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[
                CostAmount(
                    amount_usd=float(len(rows)),
                    basis="actual",
                    label="Anomaly count",
                )
            ],
            missing=MissingDataBanner(state=snapshot.state.value, message=snapshot.summary),
            details={
                "drilldown_levels": ["model", "application", "user", "invocation", "template"],
            },
            notes=[
                "Click an anomaly row to drill into the suggested grain when telemetry permits.",
            ],
        )

    def recommendations(
        self, filters: GlobalFilters, pagination: PaginationParams
    ) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="recommendations",
                title="Recommendations",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("recommendations"),
                kpis=[
                    CostAmount(
                        amount_usd=335.0,
                        basis="projected",
                        label="Projected savings midpoint (not guaranteed)",
                    )
                ],
                notes=[
                    "SYNTHETIC DEMO DATA — not from your AWS account",
                    "Savings are never guaranteed; remediations are never auto-applied.",
                ],
                demo=True,
            )
        metrics, labels = self._collect_cross_lens_metrics()
        engine = RecommendationEngineService(settings=self.config.recommendation_engine)
        report = engine.evaluate(
            build_context(
                metrics=metrics,
                labels=labels,
                account_id=filters.account_id,
                environment=filters.environment,
            )
        )
        # Seed optimization outcome plans for tracked remediations (never auto-applied).
        outcomes_repo = OptimizationOutcomesRepository(self.db_path)
        outcomes_repo.initialize()
        existing = {o.finding_id for o in outcomes_repo.list_outcomes(limit=500) if o.finding_id}
        for finding in report.findings[:25]:
            if finding.finding_id in existing:
                continue
            outcomes_repo.upsert(
                plan_outcome_from_finding(
                    finding_id=finding.finding_id,
                    rule_id=finding.rule_id,
                    title=finding.title,
                    application=finding.affected_application,
                    model_id=finding.affected_model,
                    current_estimated_cost_usd=finding.current_estimated_cost_usd,
                    projected_savings_usd_low=finding.projected_savings_usd_low,
                    projected_savings_usd_high=finding.projected_savings_usd_high,
                )
            )
        rows = [
            {
                "finding_id": f.finding_id,
                "severity": f.severity.value,
                "title": f.title,
                "affected_resource": f.affected_resource,
                "affected_application": f.affected_application,
                "affected_model": f.affected_model,
                "root_cause_hypothesis": f.root_cause_hypothesis,
                "current_estimated_cost_usd": f.current_estimated_cost_usd,
                "measurement_period": f.measurement_period,
                "calculation_method": f.calculation_method,
                "observed_evidence": f.observed_evidence,
                "projected_savings_low": f.projected_savings_usd_low,
                "projected_savings_high": f.projected_savings_usd_high,
                "allocated_savings_usd": f.allocated_savings_usd,
                "confidence": f.confidence.value,
                "latency_impact": f.latency_impact,
                "quality_risks": f.quality_risks,
                "security_risks": f.security_risks,
                "operational_risk": f.operational_risk.value,
                "code_or_config_changes": f.code_or_config_changes,
                "remediation_steps": f.remediation_steps,
                "validation_plan": f.validation_plan,
                "rollback_plan": f.rollback_plan,
                "savings_guaranteed": False,
                "unsupported_conclusion": f.unsupported_conclusion,
            }
            for f in report.findings
        ]
        return self._envelope(
            view="recommendations",
            title="Developer Remediations",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[
                CostAmount(
                    amount_usd=report.total_allocated_savings_usd,
                    basis="projected",
                    label="Allocated projected savings (not guaranteed)",
                )
            ],
            missing=MissingDataBanner(state=report.state.value, message=report.summary),
            details={
                "ruleset_version": report.ruleset_version,
                "report_id": report.report_id,
                "optimization_tracking": "/optimization-tracking",
            },
            notes=[
                "Projected savings are conservative ranges only.",
                "Every finding includes evidence, application/model attribution when known, "
                "root-cause hypothesis, code/config changes, latency impact, risks, and validation steps.",
                "Remediations are never auto-applied; track realized savings under Optimization Tracking.",
            ],
        )

    def simulator(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="simulator",
                title="Savings Simulator",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("simulator"),
                kpis=[
                    CostAmount(
                        amount_usd=1062.5,
                        basis="projected",
                        label="What-if projected midpoint (not guaranteed)",
                    )
                ],
                notes=["SYNTHETIC DEMO DATA — what-if results are never guaranteed."],
                demo=True,
            )
        metrics: dict[str, float] = {}
        finops = self._latest_finops()
        if finops:
            metrics.update({k: float(v) for k, v in finops.metrics.items()})
            metrics.setdefault(
                "estimated_model_spend_usd",
                sum(i.amount_usd for i in finops.line_items if i.basis == CostBasis.ESTIMATED),
            )
        engine = RecommendationEngineService(settings=self.config.recommendation_engine)
        report = engine.evaluate(
            build_context(metrics=metrics or {"estimated_model_spend_usd": 0.0})
        )
        rows = [
            {
                "scenario": w.scenario.value,
                "baseline_usd": w.baseline_spend_usd,
                "projected_savings_low": w.projected_savings_usd_low,
                "projected_savings_high": w.projected_savings_usd_high,
                "savings_guaranteed": False,
            }
            for w in report.what_if_results
        ]
        return self._envelope(
            view="simulator",
            title="Savings Simulator",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[
                CostAmount(
                    amount_usd=sum(filter(None, (r["projected_savings_high"] for r in rows))) / 2
                    if rows
                    else None,
                    basis="projected",
                    label="Illustrative what-if total (do not stack with recommendations)",
                )
            ],
            notes=[
                "What-if savings overlap recommendation exclusivity groups — do not double count.",
                "Savings are never guaranteed.",
            ],
        )

    def graph(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            graph = {
                "nodes": [
                    {"id": "kb-claims", "label": "KB claims", "kind": "knowledge_base"},
                    {"id": "agent-claims", "label": "claims-agent", "kind": "agent"},
                    {"id": "model-sonnet", "label": "claude-3-5-sonnet", "kind": "model"},
                    {"id": "s3-artifacts", "label": "s3://ai-artifacts", "kind": "s3"},
                ],
                "edges": [
                    {
                        "source": "agent-claims",
                        "target": "kb-claims",
                        "confidence": "confirmed",
                    },
                    {
                        "source": "agent-claims",
                        "target": "model-sonnet",
                        "confidence": "confirmed",
                    },
                    {
                        "source": "kb-claims",
                        "target": "s3-artifacts",
                        "confidence": "inferred",
                    },
                ],
            }
            return self._envelope(
                view="graph",
                title="Resource Dependency Graph",
                filters=filters,
                pagination=pagination,
                rows=[],
                kpis=[],
                graph=graph,
                notes=["SYNTHETIC DEMO DATA — edges labeled confirmed vs inferred."],
                demo=True,
            )
        repo = InventoryRepository(self.db_path)
        repo.initialize()
        summary = repo.latest_snapshot_summary()
        if summary is None:
            return self._envelope(
                view="graph",
                title="Resource Dependency Graph",
                filters=filters,
                pagination=pagination,
                rows=[],
                kpis=[],
                missing=MissingDataBanner(
                    state="MISSING",
                    message="No inventory snapshots. Run discover-inventory.",
                ),
                graph={"nodes": [], "edges": []},
            )
        snapshot_id = str(summary["snapshot_id"])
        resources = repo.list_resources(snapshot_id)
        edges = repo.list_edges(snapshot_id)
        nodes = [
            {
                "id": r.resource_id,
                "label": r.name or r.resource_id,
                "kind": r.kind,
                "account_id": r.account_id,
                "region": r.region,
            }
            for r in resources[:500]
        ]
        edge_payload = [
            {
                "source": e.source_resource_id,
                "target": e.target_resource_id,
                "confidence": e.confidence,
                "relationship": e.relationship_type,
            }
            for e in edges[:1000]
        ]
        return self._envelope(
            view="graph",
            title="Resource Dependency Graph",
            filters=filters,
            pagination=pagination,
            rows=[],
            kpis=[
                CostAmount(amount_usd=float(len(nodes)), basis="actual", label="Nodes"),
                CostAmount(amount_usd=float(len(edge_payload)), basis="actual", label="Edges"),
            ],
            graph={"nodes": nodes, "edges": edge_payload},
            missing=MissingDataBanner(state=str(summary["state"]), message="Inventory dependency graph"),
            notes=["Edges declare confirmed vs inferred confidence."],
        )

    def coverage(self, filters: GlobalFilters, pagination: PaginationParams) -> DashboardEnvelope:
        if self.use_demo(filters):
            return self._envelope(
                view="coverage",
                title="Data Coverage and Configuration",
                filters=filters,
                pagination=pagination,
                rows=demo_data.demo_table_rows("coverage"),
                kpis=[],
                details={
                    "read_only": self.config.app.read_only,
                    "allow_llm_invocations": self.config.app.allow_llm_invocations,
                    "auth_enabled": self.config.api.auth_enabled,
                    "demo_mode": True,
                },
                notes=["SYNTHETIC DEMO DATA — configuration values still reflect this process."],
                demo=True,
            )
        rows = []
        for name, repo in (
            ("bedrock_finops", FinOpsRepository(self.db_path)),
            ("prompt_analytics", PromptAnalyticsRepository(self.db_path)),
            ("agentops", AgentOpsRepository(self.db_path)),
            ("rag_optimization", RagAnalyticsRepository(self.db_path)),
            ("latency_analysis", LatencyRepository(self.db_path)),
            ("storage_optimization", StorageOptimizationRepository(self.db_path)),
        ):
            repo.initialize()
            summary = repo.latest_summary()
            rows.append(
                {
                    "lens": name,
                    "state": summary["state"] if summary else "MISSING",
                    "snapshot": summary["snapshot_id"] if summary else None,
                }
            )
        inv = InventoryRepository(self.db_path)
        inv.initialize()
        inv_summary = inv.latest_snapshot_summary()
        rows.append(
            {
                "lens": "inventory",
                "state": inv_summary["state"] if inv_summary else "MISSING",
                "snapshot": inv_summary["snapshot_id"] if inv_summary else None,
            }
        )
        return self._envelope(
            view="coverage",
            title="Data Coverage and Configuration",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[],
            details={
                "read_only": self.config.app.read_only,
                "allow_llm_invocations": self.config.app.allow_llm_invocations,
                "auth_enabled": self.config.api.auth_enabled,
                "demo_mode": self.config.api.demo_mode,
                "enabled_accounts": sum(1 for a in self.config.aws.accounts if a.enabled),
                "default_region": self.config.aws.default_region,
            },
            notes=["Missing lens snapshots are explicit — never treated as zero spend."],
        )

    def optimization_tracking(
        self, filters: GlobalFilters, pagination: PaginationParams
    ) -> DashboardEnvelope:
        if self.use_demo(filters):
            rows = [
                {
                    "outcome_id": "demo-out-1",
                    "title": "Trim oversized prompt template",
                    "application": "claims-assistant",
                    "model_id": "anthropic.claude-3-5-sonnet",
                    "baseline_spend_usd": 1200.0,
                    "post_spend_usd": 860.0,
                    "projected_savings_high": 400.0,
                    "realized_savings_usd": 340.0,
                    "status": "measured",
                    "savings_guaranteed": False,
                }
            ]
            return self._envelope(
                view="optimization_tracking",
                title="Optimization Tracking",
                filters=filters,
                pagination=pagination,
                rows=rows,
                kpis=[
                    CostAmount(
                        amount_usd=340.0,
                        basis="projected",
                        label="Demo realized savings (synthetic)",
                    )
                ],
                notes=["SYNTHETIC DEMO DATA — not from your AWS account"],
                demo=True,
            )
        repo = OptimizationOutcomesRepository(self.db_path)
        repo.initialize()
        outcomes = repo.list_outcomes(limit=200)
        metrics = repo.summary_metrics()
        rows = [
            {
                "outcome_id": o.outcome_id,
                "finding_id": o.finding_id,
                "rule_id": o.rule_id,
                "title": o.title,
                "application": o.application,
                "model_id": o.model_id,
                "baseline_spend_usd": o.baseline_spend_usd,
                "post_spend_usd": o.post_spend_usd,
                "projected_savings_low": o.projected_savings_usd_low,
                "projected_savings_high": o.projected_savings_usd_high,
                "realized_savings_usd": o.realized_savings_usd,
                "status": o.status.value,
                "savings_guaranteed": False,
            }
            for o in outcomes
        ]
        return self._envelope(
            view="optimization_tracking",
            title="Optimization Tracking",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[
                CostAmount(
                    amount_usd=metrics.get("realized_savings_usd_total"),
                    basis="projected",
                    label="Realized savings (measured windows only)",
                ),
                CostAmount(
                    amount_usd=metrics.get("projected_savings_high_tracked"),
                    basis="projected",
                    label="Projected savings high (tracked plans)",
                ),
            ],
            missing=MissingDataBanner(
                state="MISSING" if not outcomes else ("AVAILABLE" if metrics.get("optimization_outcomes_measured") else "PARTIAL"),
                message=(
                    "No optimization outcomes yet. Open Recommendations to seed planned baselines."
                    if not outcomes
                    else "Capture baseline and post-change spend explicitly; remediations are never auto-applied."
                ),
            ),
            notes=[
                "Before/after tracking measures realized savings only from operator-captured spend windows.",
                "Projected ranges are never treated as guaranteed savings.",
            ],
        )

    def drilldown(
        self,
        filters: GlobalFilters,
        pagination: PaginationParams,
        *,
        level: str,
        parent_id: str | None = None,
    ) -> DashboardEnvelope:
        level = level.lower().strip()
        allowed = {"month", "model", "application", "user", "agent", "invocation", "template"}
        if level not in allowed:
            raise ValueError(
                "level must be month, model, application, user, agent, invocation, or template"
            )

        if self.use_demo(filters):
            next_map = {
                "month": "model",
                "model": "application",
                "application": "user",
                "user": "invocation",
                "agent": "invocation",
                "template": "invocation",
                "invocation": None,
            }
            rows = [
                {
                    "id": f"demo-{level}-1",
                    "label": f"Demo {level} row for {parent_id or 'root'}",
                    "actual_usd": 1200.0 if level != "invocation" else None,
                    "estimated_usd": 1150.0,
                    "cost_basis": "actual" if level != "invocation" else "estimated",
                    "next_level": next_map[level],
                    "telemetry_available": True,
                },
                {
                    "id": f"demo-{level}-2",
                    "label": f"Demo {level} alternate",
                    "actual_usd": 800.0 if level != "invocation" else None,
                    "estimated_usd": 760.0,
                    "cost_basis": "estimated",
                    "next_level": next_map[level],
                    "telemetry_available": True,
                },
            ]
            return self._envelope(
                view="drilldown",
                title=f"Cost Drill-down ({level})",
                filters=filters,
                pagination=pagination,
                rows=rows,
                kpis=[],
                details={"level": level, "parent_id": parent_id},
                notes=[
                    "SYNTHETIC DEMO DATA — not from your AWS account",
                    "Invocation-level rows require prompt/agent telemetry.",
                ],
                demo=True,
            )

        if level == "month":
            overview = self.overview(filters, pagination)
            rows = [
                {
                    "id": r["period"],
                    "label": r["period"],
                    "actual_usd": r.get("actual_usd"),
                    "estimated_usd": r.get("estimated_usd"),
                    "cost_basis": "actual",
                    "next_level": "model",
                }
                for r in (overview.table.rows if overview.table else [])
            ]
        elif level == "model":
            models = self.models(filters, pagination)
            rows = [
                {
                    "id": r.get("model"),
                    "label": r.get("model"),
                    "actual_usd": r.get("actual_usd"),
                    "estimated_usd": r.get("estimated_usd"),
                    "cost_basis": r.get("cost_basis"),
                    "next_level": "application",
                }
                for r in (models.table.rows if models.table else [])
            ]
        elif level == "application":
            apps = self.applications(filters, pagination)
            rows = [
                {
                    "id": r["application"],
                    "label": r["application"],
                    "actual_usd": r.get("actual_usd"),
                    "estimated_usd": r.get("estimated_usd"),
                    "cost_basis": r.get("cost_basis"),
                    "next_level": "user",
                }
                for r in (apps.table.rows if apps.table else [])
            ]
        elif level == "user":
            users = self.users(filters, pagination)
            rows = [
                {
                    "id": r.get("user_fingerprint"),
                    "label": r.get("user_fingerprint"),
                    "actual_usd": None,
                    "estimated_usd": r.get("estimated_usd"),
                    "cost_basis": r.get("cost_basis"),
                    "next_level": "invocation",
                }
                for r in (users.table.rows if users.table else [])
            ]
        elif level == "template":
            prompts = self.prompts(filters, pagination)
            rows = [
                {
                    "id": r.get("template_id") or r.get("finding_id"),
                    "label": r.get("template_id") or r.get("title") or r.get("finding_id"),
                    "actual_usd": None,
                    "estimated_usd": r.get("estimated_usd"),
                    "cost_basis": r.get("cost_basis") or "estimated",
                    "next_level": "invocation",
                }
                for r in (prompts.table.rows if prompts.table else [])
            ]
        elif level == "agent":
            agents = self.agents(filters, pagination)
            rows = [
                {
                    "id": r.get("agent_id"),
                    "label": r.get("agent_id"),
                    "actual_usd": None,
                    "estimated_usd": r.get("estimated_usd"),
                    "cost_basis": "estimated",
                    "next_level": "invocation",
                }
                for r in (agents.table.rows if agents.table else [])
            ]
        else:
            rows = [
                {
                    "id": "telemetry-required",
                    "label": "Individual invocations require prompt analytics records",
                    "actual_usd": None,
                    "estimated_usd": None,
                    "cost_basis": "missing",
                    "next_level": None,
                    "telemetry_available": False,
                }
            ]
        return self._envelope(
            view="drilldown",
            title=f"Cost Drill-down ({level})",
            filters=filters,
            pagination=pagination,
            rows=rows,
            kpis=[],
            details={"level": level, "parent_id": parent_id},
            notes=["Drill-down stops when invocation telemetry is unavailable."],
        )

    def _missing_view(
        self,
        view: str,
        title: str,
        filters: GlobalFilters,
        pagination: PaginationParams,
        message: str | None = None,
    ) -> DashboardEnvelope:
        return self._envelope(
            view=view,
            title=title,
            filters=filters,
            pagination=pagination,
            rows=[],
            kpis=[CostAmount(amount_usd=None, basis="missing", label="No snapshot")],
            missing=MissingDataBanner(
                state="MISSING",
                message=message or f"No data for {title}. Run the corresponding analyzer or enable demo mode.",
            ),
        )

    def build_view(
        self,
        view: str,
        filters: GlobalFilters,
        pagination: PaginationParams,
        **kwargs: Any,
    ) -> DashboardEnvelope:
        mapping = {
            "overview": self.overview,
            "models": self.models,
            "applications": self.applications,
            "users": self.users,
            "prompts": self.prompts,
            "agents": self.agents,
            "latency": self.latency,
            "rag": self.rag,
            "storage": self.storage,
            "anomalies": self.anomalies,
            "recommendations": self.recommendations,
            "optimization_tracking": self.optimization_tracking,
            "simulator": self.simulator,
            "graph": self.graph,
            "coverage": self.coverage,
        }
        if view == "drilldown":
            return self.drilldown(
                filters,
                pagination,
                level=str(kwargs.get("level", "month")),
                parent_id=kwargs.get("parent_id"),
            )
        handler = mapping.get(view)
        if handler is None:
            raise ValueError(f"unknown view: {view}")
        return handler(filters, pagination)
