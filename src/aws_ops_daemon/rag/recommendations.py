"""Generate RAG optimization recommendations with risks, savings, and validation."""

from __future__ import annotations

from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.rag.models import (
    ChunkingStrategy,
    EmbeddingCostEstimate,
    EvaluationMetrics,
    IngestionAnalytics,
    KnowledgeBaseCostAttribution,
    KnowledgeBaseProfile,
    RagRecommendation,
    RetrievalPassiveStats,
    SpendDriverFinding,
)
from aws_ops_daemon.schemas.common import MissingDataState


def generate_rag_recommendations(
    *,
    knowledge_bases: list[KnowledgeBaseProfile],
    ingestion_analytics: list[IngestionAnalytics],
    retrieval_stats: list[RetrievalPassiveStats],
    embedding_costs: list[EmbeddingCostEstimate],
    evaluations: list[EvaluationMetrics],
    settings: RagSettings,
    attributions: list[KnowledgeBaseCostAttribution] | None = None,
    spend_drivers: list[SpendDriverFinding] | None = None,
) -> list[RagRecommendation]:
    recommendations: list[RagRecommendation] = []
    recommendations.extend(
        _chunking_recs(knowledge_bases, retrieval_stats, settings, attributions or [])
    )
    recommendations.extend(_metadata_filter_recs(knowledge_bases, retrieval_stats, settings))
    recommendations.extend(_top_k_recs(retrieval_stats, evaluations, settings, attributions or []))
    recommendations.extend(_hybrid_search_recs(retrieval_stats, evaluations, settings))
    recommendations.extend(_rerank_recs(retrieval_stats, evaluations))
    recommendations.extend(_context_budget_recs(retrieval_stats, settings, attributions or []))
    recommendations.extend(_ingestion_recs(ingestion_analytics, embedding_costs, settings))
    recommendations.extend(_parsing_recs(knowledge_bases, ingestion_analytics))
    recommendations.extend(_embedding_model_recs(embedding_costs, attributions or []))
    recommendations.extend(_driver_backed_recs(spend_drivers or [], attributions or []))
    return recommendations


def _chunking_recs(
    knowledge_bases: list[KnowledgeBaseProfile],
    retrieval_stats: list[RetrievalPassiveStats],
    settings: RagSettings,
    attributions: list[KnowledgeBaseCostAttribution],
) -> list[RagRecommendation]:
    recs: list[RagRecommendation] = []
    high_dup = [
        s
        for s in retrieval_stats
        if s.duplicate_chunk_rate is not None
        and s.duplicate_chunk_rate >= settings.duplicate_chunk_rate_threshold
    ]
    large_fixed = [
        kb
        for kb in knowledge_bases
        if kb.chunking_strategy == ChunkingStrategy.FIXED_SIZE
        and kb.chunk_max_tokens is not None
        and kb.chunk_max_tokens >= 512
        and (kb.chunk_overlap_percentage or 0) >= 20
    ]
    if high_dup or large_fixed:
        token_high = _sum_context_tokens(high_dup)
        usd = _sum_rag_usd(attributions, [s.knowledge_base_id for s in high_dup])
        recs.append(
            RagRecommendation(
                recommendation_id="rag-chunking-overlap",
                category="chunking",
                title="Tune chunk size and overlap to reduce duplicate retrieval",
                summary=(
                    "High duplicate-chunk rates or large fixed chunks with high overlap suggest "
                    "re-chunking with lower overlap or hierarchical/semantic strategies."
                ),
                severity="medium",
                confidence="medium",
                projected_token_savings_low=int(token_high * 0.10) if token_high else None,
                projected_token_savings_high=int(token_high * 0.35) if token_high else None,
                projected_usd_savings_low=_usd_slice(usd, 0.10),
                projected_usd_savings_high=_usd_slice(usd, 0.35),
                quality_risks=[
                    "Smaller chunks may reduce multi-sentence answer completeness.",
                    "Re-ingestion can temporarily lower recall until indexing completes.",
                ],
                implementation_steps=[
                    "Lower fixed-size overlap (e.g., 10–15%) or switch to hierarchical/semantic chunking.",
                    "Update data-source vectorIngestionConfiguration.chunkingConfiguration.",
                    "Schedule a deliberate re-ingestion (never auto-started by this tool).",
                ],
                migration_requirements=[
                    "Update data-source vectorIngestionConfiguration.chunkingConfiguration.",
                    "Re-run ingestion for affected data sources (explicit operator action).",
                    "Preserve metadata attributes used by filters.",
                ],
                validation_steps=[
                    "Compare duplicate_chunk_rate before/after on passive logs.",
                    "Run authorized evaluation dataset for Recall@K and context precision.",
                    "Spot-check answer completeness on critical queries.",
                ],
                evidence={
                    "high_duplicate_stats": len(high_dup),
                    "large_fixed_kbs": [kb.knowledge_base_id for kb in large_fixed],
                    "threshold": settings.duplicate_chunk_rate_threshold,
                },
            )
        )
    unknown = [kb for kb in knowledge_bases if kb.chunking_strategy == ChunkingStrategy.UNKNOWN]
    if unknown:
        recs.append(
            RagRecommendation(
                recommendation_id="rag-chunking-visibility",
                category="chunking",
                title="Document or expose missing chunking configuration",
                summary="Some knowledge bases lack observable chunking settings in GetDataSource.",
                severity="low",
                confidence="high",
                quality_risks=["Opaque chunking hinders safe tuning and incident response."],
                implementation_steps=["Ensure data sources publish vectorIngestionConfiguration."],
                migration_requirements=["Ensure data sources publish vectorIngestionConfiguration."],
                validation_steps=["Re-run discovery and confirm chunk_max_tokens/overlap populate."],
                evidence={"kb_ids": [kb.knowledge_base_id for kb in unknown]},
            )
        )
    return recs


def _metadata_filter_recs(
    knowledge_bases: list[KnowledgeBaseProfile],
    retrieval_stats: list[RetrievalPassiveStats],
    settings: RagSettings,
) -> list[RagRecommendation]:
    empty = [
        s
        for s in retrieval_stats
        if s.empty_result_rate is not None and s.empty_result_rate >= settings.empty_result_rate_threshold
    ]
    no_filter_signal = [kb for kb in knowledge_bases if kb.metadata_filtering_supported is not True]
    if empty and no_filter_signal:
        return [
            RagRecommendation(
                recommendation_id="rag-metadata-filtering",
                category="metadata_filtering",
                title="Adopt metadata filters to reduce empty or noisy retrievals",
                summary=(
                    "Elevated empty-result rates with weak metadata-filter signals suggest "
                    "adding structured attributes and filter expressions at query time."
                ),
                severity="high",
                confidence="medium",
                quality_risks=[
                    "Over-filtering can exclude relevant documents and lower Recall@K.",
                    "Incorrect attribute schemas cause silent empty results.",
                ],
                implementation_steps=[
                    "Define stable metadata keys during ingestion.",
                    "Update retrieval clients to pass vectorSearchConfiguration.filter.",
                    "Backfill metadata for existing corpora if required.",
                ],
                migration_requirements=[
                    "Define stable metadata keys during ingestion.",
                    "Update retrieval clients to pass vectorSearchConfiguration.filter.",
                    "Backfill metadata for existing corpora if required.",
                ],
                validation_steps=[
                    "Measure empty_result_rate after filter rollout.",
                    "Evaluate Recall@K on approved dataset with and without filters.",
                    "Confirm filter keys exist on indexed documents.",
                ],
                evidence={
                    "empty_result_stats": len(empty),
                    "kbs_without_filter_signal": [kb.knowledge_base_id for kb in no_filter_signal],
                },
            )
        ]
    return []


def _top_k_recs(
    retrieval_stats: list[RetrievalPassiveStats],
    evaluations: list[EvaluationMetrics],
    settings: RagSettings,
    attributions: list[KnowledgeBaseCostAttribution],
) -> list[RagRecommendation]:
    large_context = [
        s
        for s in retrieval_stats
        if s.avg_rag_context_tokens is not None
        and s.avg_rag_context_tokens >= settings.large_context_token_threshold
    ]
    high_k = [
        s
        for s in retrieval_stats
        if s.avg_top_k is not None and s.avg_top_k >= settings.excessive_top_k_threshold
    ]
    low_precision = [
        e
        for e in evaluations
        if e.context_precision is not None and e.context_precision < 0.4 and e.top_k >= 10
    ]
    offenders = large_context or high_k
    if offenders or low_precision:
        tokens = _sum_context_tokens(offenders)
        usd = _sum_rag_usd(attributions, [s.knowledge_base_id for s in offenders])
        return [
            RagRecommendation(
                recommendation_id="rag-top-k",
                category="top_k",
                title="Reduce Top-K or tighten returned context size",
                summary=(
                    "Large RAG context contribution, excessive Top-K, or low context precision "
                    "indicates over-retrieval; try lower Top-K with optional reranking."
                ),
                severity="medium",
                confidence="medium",
                projected_token_savings_low=int(tokens * 0.20) if tokens else None,
                projected_token_savings_high=int(tokens * 0.50) if tokens else None,
                projected_usd_savings_low=_usd_slice(usd, 0.20),
                projected_usd_savings_high=_usd_slice(usd, 0.50),
                quality_risks=[
                    "Lower Top-K may miss relevant passages (Recall@K regression).",
                ],
                implementation_steps=[
                    "Lower numberOfResults toward an evaluated Top-K grid (e.g., 3/5/10).",
                    "Align prompt templates with fewer context blocks.",
                    "Optionally add reranking before applying a context budget.",
                ],
                migration_requirements=[
                    "Update client retrievalConfiguration.vectorSearchConfiguration.numberOfResults.",
                    "Align prompt templates with fewer context blocks.",
                ],
                validation_steps=[
                    "Compare Recall@K, MRR, and nDCG across Top-K grid on approved dataset.",
                    "Track avg_rag_context_tokens and model input token share passively.",
                ],
                evidence={
                    "large_context_stats": len(large_context),
                    "excessive_top_k_stats": len(high_k),
                    "top_k_threshold": settings.excessive_top_k_threshold,
                    "low_precision_evals": [
                        {"kb": e.knowledge_base_id, "top_k": e.top_k, "precision": e.context_precision}
                        for e in low_precision
                    ],
                },
            )
        ]
    return []


def _hybrid_search_recs(
    retrieval_stats: list[RetrievalPassiveStats],
    evaluations: list[EvaluationMetrics],
    settings: RagSettings,
) -> list[RagRecommendation]:
    weak_recall = [e for e in evaluations if e.recall_at_k is not None and e.recall_at_k < 0.5]
    failures = [
        s
        for s in retrieval_stats
        if s.failure_rate is not None and s.failure_rate >= settings.retrieval_failure_rate_threshold
    ]
    if weak_recall or (failures and not evaluations):
        return [
            RagRecommendation(
                recommendation_id="rag-hybrid-search",
                category="hybrid_search",
                title="Enable hybrid search for sparse + dense retrieval",
                summary=(
                    "Weak Recall@K or unstable retrieval suggests evaluating hybrid "
                    "(semantic + keyword) search where the vector store supports it."
                ),
                severity="medium",
                confidence="low",
                quality_risks=[
                    "Hybrid ranking can surface keyword-heavy but semantically weak chunks.",
                    "Store-specific hybrid support and costs vary.",
                ],
                implementation_steps=[
                    "Confirm vector store hybrid capabilities (e.g., OpenSearch Serverless).",
                    "Update retrievalConfiguration overrideSearchType / hybrid settings.",
                    "Revisit metadata filters after hybrid enablement.",
                ],
                migration_requirements=[
                    "Confirm vector store hybrid capabilities (e.g., OpenSearch Serverless).",
                    "Update retrievalConfiguration overrideSearchType / hybrid settings.",
                    "Revisit metadata filters after hybrid enablement.",
                ],
                validation_steps=[
                    "A/B authorized evaluation: vector-only vs hybrid for Recall@K and MRR.",
                    "Monitor empty_result_rate and duplicate_chunk_rate after change.",
                ],
                evidence={"weak_recall_evals": len(weak_recall), "failure_stats": len(failures)},
            )
        ]
    return []


def _rerank_recs(
    retrieval_stats: list[RetrievalPassiveStats],
    evaluations: list[EvaluationMetrics],
) -> list[RagRecommendation]:
    low_mrr = [e for e in evaluations if e.mrr is not None and e.mrr < 0.4]
    high_k = [
        s
        for s in retrieval_stats
        if s.avg_top_k is not None and s.avg_top_k >= 10 and (s.duplicate_chunk_rate or 0) >= 0.1
    ]
    if low_mrr or high_k:
        return [
            RagRecommendation(
                recommendation_id="rag-reranking",
                category="reranking",
                title="Add or tune reranking for precision at low ranks",
                summary=(
                    "Low MRR or high Top-K with duplicates suggests a reranker to promote "
                    "relevant chunks while keeping a smaller final context budget."
                ),
                severity="medium",
                confidence="medium",
                quality_risks=[
                    "Rerankers add latency and cost.",
                    "Misconfigured rerankers can demote relevant evidence.",
                ],
                implementation_steps=[
                    "Integrate a supported reranking model or pipeline stage.",
                    "Budget rerank latency SLOs and attributable cost tracking.",
                    "Keep Retrieve-only evaluation path separate from generation.",
                ],
                migration_requirements=[
                    "Integrate a supported reranking model or pipeline stage.",
                    "Budget rerank latency SLOs and attributable cost tracking.",
                    "Keep Retrieve-only evaluation path separate from generation.",
                ],
                validation_steps=[
                    "Measure MRR/nDCG before vs after rerank on approved dataset.",
                    "Track rerank_latency_ms from passive logs/traces.",
                    "Confirm context precision improves without Recall@K collapse.",
                ],
                evidence={"low_mrr_evals": len(low_mrr), "high_top_k_stats": len(high_k)},
            )
        ]
    return []


def _context_budget_recs(
    retrieval_stats: list[RetrievalPassiveStats],
    settings: RagSettings,
    attributions: list[KnowledgeBaseCostAttribution],
) -> list[RagRecommendation]:
    offenders = [
        s
        for s in retrieval_stats
        if s.avg_rag_context_tokens is not None
        and s.avg_rag_context_tokens >= settings.large_context_token_threshold
    ]
    if not offenders:
        return []
    tokens = _sum_context_tokens(offenders)
    usd = _sum_rag_usd(attributions, [s.knowledge_base_id for s in offenders])
    return [
        RagRecommendation(
            recommendation_id="rag-context-budget",
            category="context_budgeting",
            title="Budget RAG context contribution to model input tokens",
            summary=(
                "RAG context is contributing a large share of model input tokens. "
                "Cap retrieved characters/tokens and prefer higher-precision chunks."
            ),
            severity="high",
            confidence="high",
            projected_token_savings_low=int(tokens * 0.25) if tokens else None,
            projected_token_savings_high=int(tokens * 0.55) if tokens else None,
            projected_usd_savings_low=_usd_slice(usd, 0.25),
            projected_usd_savings_high=_usd_slice(usd, 0.55),
            quality_risks=[
                "Aggressive truncation may drop supporting evidence for long-form answers.",
            ],
            implementation_steps=[
                "Enforce max context tokens in the orchestration layer.",
                "Optionally compress or summarize retrieved chunks before prompting.",
                "Align Top-K and chunk size with the budget.",
            ],
            migration_requirements=[
                "Enforce max context tokens in the orchestration layer.",
                "Optionally compress or summarize retrieved chunks before prompting.",
                "Align Top-K and chunk size with the budget.",
            ],
            validation_steps=[
                "Track avg_rag_context_tokens vs total input tokens from invocation logs.",
                "Validate answer correctness on approved dataset after budgeting.",
            ],
            evidence={
                "offenders": [
                    {
                        "kb": s.knowledge_base_id,
                        "avg_rag_context_tokens": s.avg_rag_context_tokens,
                    }
                    for s in offenders
                ]
            },
        )
    ]


def _ingestion_recs(
    ingestion_analytics: list[IngestionAnalytics],
    embedding_costs: list[EmbeddingCostEstimate],
    settings: RagSettings,
) -> list[RagRecommendation]:
    repeated = [
        row
        for row in ingestion_analytics
        if row.repeated_modification_documents >= 1
        or row.total_modified >= settings.repeated_modification_threshold * max(1, row.job_count)
        or row.failed_job_count >= 2
        or (row.document_churn_rate or 0) >= 0.5
    ]
    if not repeated:
        return []
    units = sum(
        c.estimated_units or 0.0
        for c in embedding_costs
        if c.knowledge_base_id in {r.knowledge_base_id for r in repeated}
    )
    return [
        RagRecommendation(
            recommendation_id="rag-reingestion-churn",
            category="ingestion",
            title="Reduce repeated document modifications causing re-embedding",
            summary=(
                "Frequent modified-document indexing, failures, or high churn increase embedding "
                "work and cost. Stabilize source updates or narrow sync scopes."
            ),
            severity="medium",
            confidence="medium",
            projected_token_savings_low=None,
            projected_token_savings_high=None,
            quality_risks=[
                "Reducing sync frequency can leave the index stale.",
            ],
            implementation_steps=[
                "Review data-source inclusion prefixes and change detection.",
                "Batch content updates to avoid thrashing individual documents.",
                "Investigate repeated failed jobs before increasing sync frequency.",
                "Do not auto-start ingestion from this tool; schedule deliberately.",
            ],
            migration_requirements=[
                "Review data-source inclusion prefixes and change detection.",
                "Batch content updates to avoid thrashing individual documents.",
                "Do not auto-start ingestion from this tool; schedule deliberately.",
            ],
            validation_steps=[
                "Compare total_modified and embedding unit proxies across windows.",
                "Confirm failed document counts do not rise after sync changes.",
            ],
            evidence={
                "repeated_rows": len(repeated),
                "embedding_unit_proxy": units,
                "embedding_cost_status": [c.status.value for c in embedding_costs],
                "failed_job_total": sum(r.failed_job_count for r in repeated),
            },
        )
    ]


def _parsing_recs(
    knowledge_bases: list[KnowledgeBaseProfile],
    ingestion_analytics: list[IngestionAnalytics],
) -> list[RagRecommendation]:
    expensive_parsing = [
        kb
        for kb in knowledge_bases
        if kb.parsing_strategy
        and any(
            token in kb.parsing_strategy.upper()
            for token in ("FOUNDATION", "BEDROCK", "LLM", "MULTIMODAL")
        )
    ]
    failed_with_parsing = [
        row
        for row in ingestion_analytics
        if row.failed_job_count >= 1 and row.parsing_strategy
    ]
    if not expensive_parsing and not failed_with_parsing:
        return []
    return [
        RagRecommendation(
            recommendation_id="rag-parsing-strategy",
            category="parsing",
            title="Review parsing strategy cost and failure modes",
            summary=(
                "Foundation-model or complex parsing strategies can dominate ingestion cost. "
                "Prefer simpler parsers when documents are text-dominant."
            ),
            severity="medium",
            confidence="low",
            quality_risks=[
                "Simpler parsers may drop tables/figures required for answers.",
            ],
            implementation_steps=[
                "Inventory parsingConfiguration per data source.",
                "Pilot default/text parsers on a sample corpus before wide rollout.",
                "Never auto-modify Knowledge Base parsing via this tool.",
            ],
            migration_requirements=[
                "Update data-source parsingConfiguration explicitly.",
                "Re-ingest only after validating sample quality.",
            ],
            validation_steps=[
                "Compare failed document counts and retrieval quality on an approved dataset.",
                "Track embedding unit proxies before/after parser changes.",
            ],
            evidence={
                "expensive_parsing_kbs": [kb.knowledge_base_id for kb in expensive_parsing],
                "failed_with_parsing": len(failed_with_parsing),
            },
        )
    ]


def _embedding_model_recs(
    embedding_costs: list[EmbeddingCostEstimate],
    attributions: list[KnowledgeBaseCostAttribution],
) -> list[RagRecommendation]:
    heavy = [c for c in embedding_costs if (c.estimated_units or 0) >= 50]
    if not heavy:
        return []
    return [
        RagRecommendation(
            recommendation_id="rag-embedding-model",
            category="embedding_model",
            title="Evaluate alternative embedding models for heavy Knowledge Bases",
            summary=(
                "High document-proxy embedding units suggest reviewing embedding model choice "
                "and re-embedding scope. USD stays MISSING without verified token rates."
            ),
            severity="low",
            confidence="low",
            quality_risks=[
                "Changing embedding models requires full re-index and can shift retrieval rankings.",
            ],
            implementation_steps=[
                "Compare embedding model Pricing rates only from AWS Pricing API evidence.",
                "Pilot a cheaper embedding model on a non-production Knowledge Base.",
                "Measure Recall@K/MRR before promoting.",
            ],
            migration_requirements=[
                "Create a new Knowledge Base or reconfigure embedding model intentionally.",
                "Plan full re-ingestion; never auto-start from this tool.",
            ],
            validation_steps=[
                "Authorized evaluation Recall@K/MRR/nDCG vs baseline.",
                "Confirm embedding unit proxies and latency after cutover.",
            ],
            evidence={
                "heavy_kbs": [
                    {
                        "kb": c.knowledge_base_id,
                        "units": c.estimated_units,
                        "model": c.embedding_model_id,
                        "usd_status": c.status.value,
                    }
                    for c in heavy
                ],
                "attribution_statuses": [a.embedding_cost_status.value for a in attributions],
            },
        )
    ]


def _driver_backed_recs(
    spend_drivers: list[SpendDriverFinding],
    attributions: list[KnowledgeBaseCostAttribution],
) -> list[RagRecommendation]:
    if not spend_drivers:
        return []
    top = spend_drivers[0]
    usd = None
    if top.knowledge_base_id:
        usd = _sum_rag_usd(attributions, [top.knowledge_base_id])
    return [
        RagRecommendation(
            recommendation_id=f"rag-spend-driver-{top.driver}",
            category="spend_driver",
            title=f"Primary Bedrock spend driver: {top.driver}",
            summary=top.summary,
            severity="high" if top.driver == "large_retrieved_context" else "medium",
            confidence=top.confidence,
            projected_usd_savings_low=_usd_slice(usd, 0.15),
            projected_usd_savings_high=_usd_slice(usd, 0.40),
            quality_risks=[
                "Mitigations that cut context or ingestion frequency can reduce answer quality.",
            ],
            implementation_steps=[
                "Prioritize remediations matching the ranked spend driver.",
                "Keep generation, retrieval, and ingestion changes separable for measurement.",
            ],
            migration_requirements=[
                "Apply remediations via explicit operator-controlled changes only.",
            ],
            validation_steps=[
                "Re-measure spend-driver ranking after changes.",
                "Confirm no unintended rise in empty_result_rate or failed ingestions.",
            ],
            evidence={"driver": top.driver, **top.evidence},
        )
    ]


def _sum_context_tokens(stats: list[RetrievalPassiveStats]) -> float:
    total = 0.0
    for row in stats:
        if row.avg_rag_context_tokens is None:
            continue
        requests = float(row.retrieval_requests or 1.0)
        total += row.avg_rag_context_tokens * requests
    return total


def _sum_rag_usd(
    attributions: list[KnowledgeBaseCostAttribution],
    kb_ids: list[str | None],
) -> float | None:
    wanted = {kb for kb in kb_ids if kb}
    values = [
        a.rag_context_estimated_usd
        for a in attributions
        if a.knowledge_base_id in wanted
        and a.rag_context_estimated_usd is not None
        and a.rag_context_cost_status == MissingDataState.AVAILABLE
    ]
    if not values:
        return None
    return float(sum(values))


def _usd_slice(total: float | None, fraction: float) -> float | None:
    if total is None:
        return None
    return float(total) * fraction
