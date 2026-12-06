"""Knowledge Base / RAG analytics orchestration service."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from aws_ops_daemon.aws.guards import ensure_read_only
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.inventory.concurrency import run_bounded
from aws_ops_daemon.finops.pricing.catalog import PricingCatalog
from aws_ops_daemon.prompts.models import NormalizedInvocationRecord
from aws_ops_daemon.rag.api_catalog import validate_rag_api_catalog
from aws_ops_daemon.rag.cost_attribution import (
    build_kb_cost_attributions,
    enrich_embedding_costs_with_pricing,
)
from aws_ops_daemon.rag.discovery import KnowledgeBaseDiscovery
from aws_ops_daemon.rag.evaluation.runner import EvaluationRunner
from aws_ops_daemon.rag.inference_correlation import correlate_kb_with_inference
from aws_ops_daemon.rag.ingestion_analytics import analyze_ingestion
from aws_ops_daemon.rag.models import (
    DataSourceProfile,
    EmbeddingCostEstimate,
    EvaluationMetrics,
    IngestionAnalytics,
    IngestionJobRecord,
    KnowledgeBaseCostAttribution,
    KnowledgeBaseProfile,
    RagAnalyticsSnapshot,
    RagCoverageReport,
    RagRecommendation,
    RetrievalPassiveStats,
)
from aws_ops_daemon.rag.passive import analyze_passive_retrieval
from aws_ops_daemon.rag.query_controls import RagQueryBudget, resolve_rag_window
from aws_ops_daemon.rag.recommendations import generate_rag_recommendations
from aws_ops_daemon.rag.repository import RagAnalyticsRepository, snapshot_state_from_parts
from aws_ops_daemon.rag.sources.cloudwatch import KnowledgeBaseMetricsCollector
from aws_ops_daemon.rag.sources.logs import PassiveRetrievalEvent, PassiveRetrievalLogSource
from aws_ops_daemon.rag.sources.traces import PassiveRetrievalTraceSource
from aws_ops_daemon.rag.spend_drivers import identify_spend_drivers
from aws_ops_daemon.schemas.common import MissingDataState
from aws_ops_daemon.storage_opt.models import KnowledgeBaseStorageAttribution

LOGGER = logging.getLogger("aws_ops_daemon.rag")


class RagAnalyticsService:
    """Discover KB configuration and analyze passive retrieval telemetry."""

    def __init__(
        self,
        config: AppConfig,
        session_factory: AwsSessionFactory | None = None,
        repository: RagAnalyticsRepository | None = None,
        pricing_catalog: PricingCatalog | None = None,
    ) -> None:
        self._config = config
        self._session_factory = session_factory or AwsSessionFactory()
        self._repository = repository or RagAnalyticsRepository(config.storage.sqlite_path)
        self._pricing_catalog = pricing_catalog

    def analyze(
        self,
        *,
        persist: bool = True,
        synthetic_events: list[PassiveRetrievalEvent] | None = None,
        provided_evaluations: list[EvaluationMetrics] | None = None,
        prompt_records: list[NormalizedInvocationRecord] | None = None,
        storage_attributions: list[KnowledgeBaseStorageAttribution] | None = None,
        pricing_catalog: PricingCatalog | None = None,
        generation_estimated_usd: float | None = None,
        vector_utilization_by_kb: dict[str, float | None] | None = None,
    ) -> RagAnalyticsSnapshot:
        ensure_read_only(self._config)
        if not self._config.features.rag_optimization:
            return RagAnalyticsSnapshot(
                snapshot_id=str(uuid.uuid4()),
                state=MissingDataState.MISSING,
                summary="rag_optimization feature flag is disabled",
            )
        validate_rag_api_catalog()
        self._repository.initialize()

        knowledge_bases: list[KnowledgeBaseProfile] = []
        data_sources: list[DataSourceProfile] = []
        ingestion_jobs: list[IngestionJobRecord] = []
        retrieval_events: list[PassiveRetrievalEvent] = list(synthetic_events or [])
        metric_aggregates: dict[str, dict[str, float | None]] = {}
        evaluations: list[EvaluationMetrics] = list(provided_evaluations or [])
        errors: list[str] = []
        eval_skip: str | None = None
        notes: list[str] = []

        targets = [
            SessionTarget(account=account, region=region)
            for account in self._config.aws.accounts
            if account.enabled
            for region in account.regions
        ]
        if not targets and synthetic_events is None:
            return RagAnalyticsSnapshot(
                snapshot_id=str(uuid.uuid4()),
                state=MissingDataState.MISSING,
                summary="no enabled account/region targets",
            )

        lookback = self._config.aws.collection.default_lookback_hours
        discovery = KnowledgeBaseDiscovery(self._config.rag, self._session_factory)
        metrics_collector = KnowledgeBaseMetricsCollector(self._config.rag, self._session_factory)
        log_source = PassiveRetrievalLogSource(self._config.rag, self._session_factory)
        trace_source = PassiveRetrievalTraceSource(self._config.rag, self._session_factory)
        evaluator = EvaluationRunner(self._config, self._session_factory)

        def _collect_target(target: SessionTarget) -> dict[str, object]:
            watermark = self._repository.get_watermark(target.account.account_id, target.region)
            start, end, incremental = resolve_rag_window(
                self._config.rag,
                lookback_hours=lookback,
                watermark=watermark,
            )
            budget = RagQueryBudget(
                settings=self._config.rag,
                window_start=start,
                window_end=end,
                incremental=incremental,
            )
            result: dict[str, object] = {
                "target": target,
                "budget": budget,
                "kbs": [],
                "data_sources": [],
                "jobs": [],
                "events": [],
                "metrics": {},
                "evaluations": [],
                "eval_skip": None,
                "error": None,
            }
            try:
                kbs, sources, jobs = discovery.discover(target)
                result["kbs"] = kbs
                result["data_sources"] = sources
                result["jobs"] = jobs
                kb_ids = [kb.knowledge_base_id for kb in kbs]
                result["metrics"] = metrics_collector.collect(
                    target=target,
                    knowledge_base_ids=kb_ids,
                    budget=budget,
                )
                if synthetic_events is None:
                    log_groups = list(self._config.prompts.cloudwatch_log_group_names)
                    result["events"] = log_source.collect(
                        target=target,
                        log_group_names=log_groups,
                        budget=budget,
                    )
                    result["events"] = list(result["events"]) + trace_source.collect(
                        target=target, budget=budget
                    )
                eval_rows, skip = evaluator.run(target=target)
                result["evaluations"] = eval_rows
                result["eval_skip"] = skip
            except Exception as exc:
                LOGGER.exception(
                    "RAG analytics failed for %s/%s",
                    target.account.account_id,
                    target.region,
                )
                result["error"] = (
                    f"{target.account.account_id}/{target.region}:"
                    f"{type(exc).__name__}:{exc}"
                )
            return result

        if targets:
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
                assert isinstance(budget, RagQueryBudget)
                notes.extend(budget.notes)
                if item["error"]:
                    errors.append(str(item["error"]))
                knowledge_bases.extend(item["kbs"])  # type: ignore[arg-type]
                data_sources.extend(item["data_sources"])  # type: ignore[arg-type]
                ingestion_jobs.extend(item["jobs"])  # type: ignore[arg-type]
                retrieval_events.extend(item["events"])  # type: ignore[arg-type]
                metrics = item["metrics"]
                assert isinstance(metrics, dict)
                metric_aggregates.update(metrics)
                evaluations.extend(item["evaluations"])  # type: ignore[arg-type]
                if item["eval_skip"] and eval_skip is None:
                    eval_skip = str(item["eval_skip"])
                target = item["target"]
                assert isinstance(target, SessionTarget)
                if persist and item["error"] is None:
                    self._repository.set_watermark(
                        target.account.account_id,
                        target.region,
                        budget.window_end,
                    )

        embedding_by_kb = {kb.knowledge_base_id: kb.embedding_model_arn for kb in knowledge_bases}
        ingestion_analytics, embedding_costs = analyze_ingestion(
            ingestion_jobs,
            self._config.rag,
            embedding_model_by_kb=embedding_by_kb,
            data_sources=data_sources,
        )
        catalog = pricing_catalog if pricing_catalog is not None else self._pricing_catalog
        if self._config.rag.attach_pricing_estimates:
            embedding_costs = enrich_embedding_costs_with_pricing(
                embedding_costs,
                catalog,
                default_region=self._config.aws.default_region,
                knowledge_bases=knowledge_bases,
            )
        retrieval_stats = analyze_passive_retrieval(
            retrieval_events,
            metric_aggregates,
            self._config.rag,
            vector_utilization_by_kb=vector_utilization_by_kb,
        )
        storage_map = {
            row.knowledge_base_id: row for row in (storage_attributions or [])
        }
        attributions = build_kb_cost_attributions(
            knowledge_bases=knowledge_bases,
            data_sources=data_sources,
            embedding_costs=embedding_costs,
            retrieval_stats=retrieval_stats,
            ingestion_analytics=ingestion_analytics,
            storage_by_kb=storage_map,
            pricing_catalog=catalog if self._config.rag.attach_pricing_estimates else None,
            inference_model_id=self._config.rag.inference_model_id_for_context_cost,
            default_region=self._config.aws.default_region,
        )
        spend_drivers = identify_spend_drivers(
            attributions=attributions,
            retrieval_stats=retrieval_stats,
            ingestion_analytics=ingestion_analytics,
            embedding_costs=embedding_costs,
            settings=self._config.rag,
            generation_estimated_usd=generation_estimated_usd,
        )
        correlations = []
        if self._config.rag.correlate_with_prompt_analytics:
            correlations = correlate_kb_with_inference(
                retrieval_stats=retrieval_stats,
                prompt_records=prompt_records,
            )
        recommendations = generate_rag_recommendations(
            knowledge_bases=knowledge_bases,
            ingestion_analytics=ingestion_analytics,
            retrieval_stats=retrieval_stats,
            embedding_costs=embedding_costs,
            evaluations=evaluations,
            settings=self._config.rag,
            attributions=attributions,
            spend_drivers=spend_drivers,
        )
        coverage = _coverage(
            knowledge_bases=knowledge_bases,
            data_sources=data_sources,
            ingestion_jobs=ingestion_jobs,
            retrieval_stats=retrieval_stats,
            eval_skip=eval_skip,
            notes=notes,
        )
        metrics = _metrics(
            knowledge_bases=knowledge_bases,
            data_sources=data_sources,
            ingestion_jobs=ingestion_jobs,
            ingestion_analytics=ingestion_analytics,
            retrieval_stats=retrieval_stats,
            evaluations=evaluations,
            recommendations=recommendations,
            embedding_costs=embedding_costs,
            attributions=attributions,
            spend_drivers=spend_drivers,
            correlations=correlations,
        )
        state = snapshot_state_from_parts(knowledge_bases=knowledge_bases, errors=errors)
        if not knowledge_bases and retrieval_events:
            state = MissingDataState.PARTIAL if errors else MissingDataState.AVAILABLE

        summary = (
            f"RAG analytics snapshot with {len(knowledge_bases)} knowledge bases, "
            f"{len(data_sources)} data sources, {len(ingestion_jobs)} ingestion jobs, "
            f"{len(retrieval_stats)} retrieval stat rows, {len(attributions)} KB cost attributions, "
            f"{len(spend_drivers)} spend drivers, {len(recommendations)} recommendations. "
            "Passive telemetry only; RetrieveAndGenerate and StartIngestionJob are never invoked."
        )
        if eval_skip:
            summary += f" Evaluation skipped: {eval_skip}."
        if errors:
            summary += f" Partial failures: {len(errors)}."

        labels = {
            "analysis_mode": "bedrock_kb_centric",
            "mutations": "never",
            "pricing_estimates": (
                "attached"
                if catalog is not None and self._config.rag.attach_pricing_estimates
                else "skipped"
            ),
            "prompt_correlation": (
                "enabled" if self._config.rag.correlate_with_prompt_analytics else "disabled"
            ),
        }

        snapshot = RagAnalyticsSnapshot(
            snapshot_id=str(uuid.uuid4()),
            created_at=datetime.now(UTC),
            state=state,
            knowledge_bases=knowledge_bases,
            data_sources=data_sources,
            ingestion_jobs=ingestion_jobs,
            ingestion_analytics=ingestion_analytics,
            embedding_costs=embedding_costs,
            retrieval_stats=retrieval_stats,
            kb_cost_attributions=attributions,
            spend_drivers=spend_drivers,
            inference_correlations=correlations,
            evaluations=evaluations,
            recommendations=recommendations,
            coverage=coverage,
            metrics=metrics,
            labels=labels,
            summary=summary,
            errors=errors,
        )
        if persist:
            self._repository.save_snapshot(snapshot)
        return snapshot


def _coverage(
    *,
    knowledge_bases: list[KnowledgeBaseProfile],
    data_sources: list[DataSourceProfile],
    ingestion_jobs: list[IngestionJobRecord],
    retrieval_stats: list[RetrievalPassiveStats],
    eval_skip: str | None,
    notes: list[str],
) -> RagCoverageReport:
    missing_chunking = sum(
        1 for kb in knowledge_bases if kb.chunk_max_tokens is None and kb.chunking_strategy.value == "UNKNOWN"
    )
    missing_embedding = sum(1 for kb in knowledge_bases if not kb.embedding_model_arn)
    missing_passive = sum(1 for row in retrieval_stats if row.status == MissingDataState.MISSING)
    return RagCoverageReport(
        knowledge_bases_discovered=len(knowledge_bases),
        data_sources_discovered=len(data_sources),
        ingestion_jobs_observed=len(ingestion_jobs),
        missing_chunking_config=missing_chunking,
        missing_embedding_model=missing_embedding,
        missing_passive_retrieval_telemetry=missing_passive,
        evaluation_skipped_reason=eval_skip,
        notes=list(notes),
    )


def _metrics(
    *,
    knowledge_bases: list[KnowledgeBaseProfile],
    data_sources: list[DataSourceProfile],
    ingestion_jobs: list[IngestionJobRecord],
    ingestion_analytics: list[IngestionAnalytics],
    retrieval_stats: list[RetrievalPassiveStats],
    evaluations: list[EvaluationMetrics],
    recommendations: list[RagRecommendation],
    embedding_costs: list[EmbeddingCostEstimate],
    attributions: list[KnowledgeBaseCostAttribution],
    spend_drivers: list,
    correlations: list,
) -> dict[str, float]:
    empty_rates = [s.empty_result_rate for s in retrieval_stats if s.empty_result_rate is not None]
    failure_rates = [s.failure_rate for s in retrieval_stats if s.failure_rate is not None]
    context_tokens = [
        s.avg_rag_context_tokens for s in retrieval_stats if s.avg_rag_context_tokens is not None
    ]
    top_ks = [s.avg_top_k for s in retrieval_stats if s.avg_top_k is not None]
    latencies = [
        s.retrieval_latency_ms for s in retrieval_stats if s.retrieval_latency_ms is not None
    ]
    dup_rates = [
        s.duplicate_chunk_rate for s in retrieval_stats if s.duplicate_chunk_rate is not None
    ]
    rag_usd = [
        a.rag_context_estimated_usd
        for a in attributions
        if a.rag_context_estimated_usd is not None
        and a.rag_context_cost_status == MissingDataState.AVAILABLE
    ]
    metrics: dict[str, float] = {
        "knowledge_bases": float(len(knowledge_bases)),
        "data_sources": float(len(data_sources)),
        "ingestion_jobs": float(len(ingestion_jobs)),
        "ingestion_analytics_rows": float(len(ingestion_analytics)),
        "retrieval_stat_rows": float(len(retrieval_stats)),
        "evaluation_rows": float(len(evaluations)),
        "recommendation_count": float(len(recommendations)),
        "embedding_cost_rows": float(len(embedding_costs)),
        "kb_cost_attribution_rows": float(len(attributions)),
        "spend_driver_findings": float(len(spend_drivers)),
        "inference_correlation_findings": float(len(correlations)),
        "avg_empty_result_rate": (sum(empty_rates) / len(empty_rates)) if empty_rates else 0.0,
        "empty_retrieval_rate": (sum(empty_rates) / len(empty_rates)) if empty_rates else 0.0,
        "avg_retrieval_failure_rate": (
            (sum(failure_rates) / len(failure_rates)) if failure_rates else 0.0
        ),
        "total_documents_modified": float(sum(row.total_modified for row in ingestion_analytics)),
        "total_documents_failed": float(sum(row.total_failed for row in ingestion_analytics)),
        "failed_ingestion_jobs": float(sum(row.failed_job_count for row in ingestion_analytics)),
        "embedding_unit_proxy_total": float(
            sum(c.estimated_units or 0.0 for c in embedding_costs)
        ),
        "estimated_ingestion_spend_usd": 0.0,  # withheld without verified embedding token rates
    }
    if context_tokens:
        metrics["avg_retrieved_context_tokens"] = sum(context_tokens) / len(context_tokens)
    if top_ks:
        metrics["avg_top_k"] = sum(top_ks) / len(top_ks)
    if latencies:
        metrics["avg_retrieval_latency_ms"] = sum(latencies) / len(latencies)
    if dup_rates:
        metrics["avg_duplicate_chunk_rate"] = sum(dup_rates) / len(dup_rates)
    if rag_usd:
        metrics["estimated_rag_context_spend_usd"] = float(sum(rag_usd))
    # Prefer the KB with highest attributed RAG context spend or token volume.
    if attributions:
        ranked = sorted(
            attributions,
            key=lambda a: (
                -(a.rag_context_estimated_usd or 0.0),
                -(a.avg_rag_context_tokens or 0.0),
            ),
        )
        metrics["top_knowledge_base_rank_score"] = float(
            (ranked[0].rag_context_estimated_usd or ranked[0].avg_rag_context_tokens or 0.0)
        )
    projected = sum(float(r.projected_token_savings_high or 0) for r in recommendations)
    metrics["projected_token_savings_high"] = projected
    return metrics
