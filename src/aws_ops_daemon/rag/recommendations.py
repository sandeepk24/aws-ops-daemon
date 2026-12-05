"""Generate RAG optimization recommendations with risks, migration, and validation."""

from __future__ import annotations

from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.rag.models import (
    ChunkingStrategy,
    EmbeddingCostEstimate,
    EvaluationMetrics,
    IngestionAnalytics,
    KnowledgeBaseProfile,
    RagRecommendation,
    RetrievalPassiveStats,
)


def generate_rag_recommendations(
    *,
    knowledge_bases: list[KnowledgeBaseProfile],
    ingestion_analytics: list[IngestionAnalytics],
    retrieval_stats: list[RetrievalPassiveStats],
    embedding_costs: list[EmbeddingCostEstimate],
    evaluations: list[EvaluationMetrics],
    settings: RagSettings,
) -> list[RagRecommendation]:
    recommendations: list[RagRecommendation] = []
    recommendations.extend(_chunking_recs(knowledge_bases, retrieval_stats))
    recommendations.extend(_metadata_filter_recs(knowledge_bases, retrieval_stats, settings))
    recommendations.extend(_top_k_recs(retrieval_stats, evaluations, settings))
    recommendations.extend(_hybrid_search_recs(retrieval_stats, evaluations, settings))
    recommendations.extend(_rerank_recs(retrieval_stats, evaluations))
    recommendations.extend(_context_budget_recs(retrieval_stats, settings))
    recommendations.extend(_ingestion_recs(ingestion_analytics, embedding_costs, settings))
    return recommendations


def _chunking_recs(
    knowledge_bases: list[KnowledgeBaseProfile],
    retrieval_stats: list[RetrievalPassiveStats],
) -> list[RagRecommendation]:
    recs: list[RagRecommendation] = []
    high_dup = [
        s
        for s in retrieval_stats
        if s.duplicate_chunk_rate is not None and s.duplicate_chunk_rate >= 0.2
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
                quality_risks=[
                    "Smaller chunks may reduce multi-sentence answer completeness.",
                    "Re-ingestion can temporarily lower recall until indexing completes.",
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
                quality_risks=["Opaque chunking hinders safe tuning and incident response."],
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
                quality_risks=[
                    "Over-filtering can exclude relevant documents and lower Recall@K.",
                    "Incorrect attribute schemas cause silent empty results.",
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
) -> list[RagRecommendation]:
    large_context = [
        s
        for s in retrieval_stats
        if s.avg_rag_context_tokens is not None
        and s.avg_rag_context_tokens >= settings.large_context_token_threshold
    ]
    low_precision = [
        e
        for e in evaluations
        if e.context_precision is not None and e.context_precision < 0.4 and e.top_k >= 10
    ]
    if large_context or low_precision:
        return [
            RagRecommendation(
                recommendation_id="rag-top-k",
                category="top_k",
                title="Reduce Top-K or tighten returned context size",
                summary=(
                    "Large RAG context contribution or low context precision at high Top-K "
                    "indicates over-retrieval; try lower Top-K with optional reranking."
                ),
                severity="medium",
                quality_risks=[
                    "Lower Top-K may miss relevant passages (Recall@K regression).",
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
    weak_recall = [
        e for e in evaluations if e.recall_at_k is not None and e.recall_at_k < 0.5
    ]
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
                quality_risks=[
                    "Hybrid ranking can surface keyword-heavy but semantically weak chunks.",
                    "Store-specific hybrid support and costs vary.",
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
                quality_risks=[
                    "Rerankers add latency and cost.",
                    "Misconfigured rerankers can demote relevant evidence.",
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
) -> list[RagRecommendation]:
    offenders = [
        s
        for s in retrieval_stats
        if s.avg_rag_context_tokens is not None
        and s.avg_rag_context_tokens >= settings.large_context_token_threshold
    ]
    if not offenders:
        return []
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
            quality_risks=[
                "Aggressive truncation may drop supporting evidence for long-form answers.",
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
    ]
    if not repeated:
        return []
    return [
        RagRecommendation(
            recommendation_id="rag-reingestion-churn",
            category="ingestion",
            title="Reduce repeated document modifications causing re-embedding",
            summary=(
                "Frequent modified-document indexing increases embedding work and cost. "
                "Stabilize source updates or narrow sync scopes."
            ),
            severity="medium",
            quality_risks=[
                "Reducing sync frequency can leave the index stale.",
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
                "embedding_cost_status": [c.status.value for c in embedding_costs],
            },
        )
    ]
