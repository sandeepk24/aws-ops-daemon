"""Identify Bedrock spend drivers: context, ingestion, embeddings, or generation."""

from __future__ import annotations

import uuid

from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.rag.models import (
    EmbeddingCostEstimate,
    IngestionAnalytics,
    KnowledgeBaseCostAttribution,
    RetrievalPassiveStats,
    SpendDriverFinding,
)
from aws_ops_daemon.schemas.common import MissingDataState


def identify_spend_drivers(
    *,
    attributions: list[KnowledgeBaseCostAttribution],
    retrieval_stats: list[RetrievalPassiveStats],
    ingestion_analytics: list[IngestionAnalytics],
    embedding_costs: list[EmbeddingCostEstimate],
    settings: RagSettings,
    generation_estimated_usd: float | None = None,
) -> list[SpendDriverFinding]:
    findings: list[SpendDriverFinding] = []
    findings.extend(_context_drivers(retrieval_stats, attributions, settings))
    findings.extend(_ingestion_drivers(ingestion_analytics, settings))
    findings.extend(_embedding_drivers(embedding_costs, attributions))
    findings.extend(_generation_drivers(generation_estimated_usd, attributions))
    # Rank by contribution share when known, else confidence + driver priority.
    priority = {
        "large_retrieved_context": 0,
        "frequent_ingestion": 1,
        "expensive_embeddings": 2,
        "excessive_generation": 3,
    }
    findings.sort(
        key=lambda f: (
            -(f.contribution_share or 0.0),
            priority.get(f.driver, 99),
        )
    )
    return findings


def _context_drivers(
    retrieval_stats: list[RetrievalPassiveStats],
    attributions: list[KnowledgeBaseCostAttribution],
    settings: RagSettings,
) -> list[SpendDriverFinding]:
    findings: list[SpendDriverFinding] = []
    attr_by_kb = {a.knowledge_base_id: a for a in attributions}
    priced = [
        a
        for a in attributions
        if a.rag_context_estimated_usd is not None
        and a.rag_context_cost_status == MissingDataState.AVAILABLE
    ]
    priced_total = sum(a.rag_context_estimated_usd or 0.0 for a in priced) or None
    for stats in retrieval_stats:
        large = (
            stats.avg_rag_context_tokens is not None
            and stats.avg_rag_context_tokens >= settings.large_context_token_threshold
        )
        high_k = (
            stats.avg_top_k is not None and stats.avg_top_k >= settings.excessive_top_k_threshold
        )
        if not (large or high_k):
            continue
        attr = attr_by_kb.get(stats.knowledge_base_id or "")
        share = None
        if attr and priced_total and attr.rag_context_estimated_usd is not None:
            share = attr.rag_context_estimated_usd / priced_total
        findings.append(
            SpendDriverFinding(
                finding_id=str(uuid.uuid4()),
                driver="large_retrieved_context",
                knowledge_base_id=stats.knowledge_base_id,
                application=stats.application,
                contribution_share=share,
                confidence="high" if share is not None else "medium",
                summary=(
                    f"KB {stats.knowledge_base_id or 'unknown'} retrieves large context "
                    f"(avg_tokens={stats.avg_rag_context_tokens}, top_k={stats.avg_top_k})."
                ),
                evidence={
                    "avg_rag_context_tokens": stats.avg_rag_context_tokens,
                    "avg_top_k": stats.avg_top_k,
                    "duplicate_chunk_rate": stats.duplicate_chunk_rate,
                    "rag_context_estimated_usd": attr.rag_context_estimated_usd if attr else None,
                },
            )
        )
    return findings


def _ingestion_drivers(
    ingestion_analytics: list[IngestionAnalytics],
    settings: RagSettings,
) -> list[SpendDriverFinding]:
    findings: list[SpendDriverFinding] = []
    for row in ingestion_analytics:
        hot = (
            row.repeated_modification_documents >= 1
            or (row.ingestion_frequency_per_day or 0) >= 2.0
            or (row.document_churn_rate or 0) >= 0.5
            or row.failed_job_count >= 2
        )
        if not hot:
            continue
        findings.append(
            SpendDriverFinding(
                finding_id=str(uuid.uuid4()),
                driver="frequent_ingestion",
                knowledge_base_id=row.knowledge_base_id,
                contribution_share=None,
                confidence="medium",
                summary=(
                    f"KB {row.knowledge_base_id} shows frequent ingestion/churn "
                    f"(freq/day={row.ingestion_frequency_per_day}, "
                    f"modified={row.total_modified}, failed_jobs={row.failed_job_count})."
                ),
                evidence={
                    "ingestion_frequency_per_day": row.ingestion_frequency_per_day,
                    "total_modified": row.total_modified,
                    "document_churn_rate": row.document_churn_rate,
                    "failed_job_count": row.failed_job_count,
                    "repeated_failed_jobs": row.repeated_failed_jobs,
                    "threshold_repeated_modification": settings.repeated_modification_threshold,
                },
            )
        )
    return findings


def _embedding_drivers(
    embedding_costs: list[EmbeddingCostEstimate],
    attributions: list[KnowledgeBaseCostAttribution],
) -> list[SpendDriverFinding]:
    findings: list[SpendDriverFinding] = []
    units = [(c.knowledge_base_id, c.estimated_units or 0.0) for c in embedding_costs]
    if not units:
        return findings
    max_units = max(u for _, u in units)
    if max_units <= 0:
        return findings
    for kb_id, unit in units:
        if unit < max_units * 0.5 and unit < 50:
            continue
        attr = next((a for a in attributions if a.knowledge_base_id == kb_id), None)
        findings.append(
            SpendDriverFinding(
                finding_id=str(uuid.uuid4()),
                driver="expensive_embeddings",
                knowledge_base_id=kb_id,
                contribution_share=None,
                confidence="low" if not attr or attr.embedding_cost_status != MissingDataState.AVAILABLE else "medium",
                summary=(
                    f"KB {kb_id} accounts for elevated embedding document-proxy units ({unit}). "
                    "USD remains withheld without verified embedding token rates."
                ),
                evidence={
                    "estimated_units": unit,
                    "embedding_estimated_usd": attr.embedding_estimated_usd if attr else None,
                    "embedding_cost_status": (
                        attr.embedding_cost_status.value if attr else MissingDataState.MISSING.value
                    ),
                },
            )
        )
    return findings


def _generation_drivers(
    generation_estimated_usd: float | None,
    attributions: list[KnowledgeBaseCostAttribution],
) -> list[SpendDriverFinding]:
    if generation_estimated_usd is None or generation_estimated_usd <= 0:
        return []
    rag_usd = sum(
        a.rag_context_estimated_usd or 0.0
        for a in attributions
        if a.rag_context_cost_status == MissingDataState.AVAILABLE
    )
    # If generation spend dwarfs attributed RAG context, flag generation as a driver.
    if rag_usd > 0 and generation_estimated_usd < rag_usd * 1.5:
        return []
    share = None
    denom = generation_estimated_usd + rag_usd
    if denom > 0:
        share = generation_estimated_usd / denom
    return [
        SpendDriverFinding(
            finding_id=str(uuid.uuid4()),
            driver="excessive_generation",
            contribution_share=share,
            confidence="medium" if rag_usd > 0 else "low",
            summary=(
                "Application generation/output spend appears material relative to attributed "
                "RAG context costs (or RAG context USD is unavailable)."
            ),
            evidence={
                "generation_estimated_usd": generation_estimated_usd,
                "rag_context_estimated_usd_total": rag_usd or None,
            },
        )
    ]
