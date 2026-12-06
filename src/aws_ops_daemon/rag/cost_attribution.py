"""Per-Knowledge-Base cost attribution for Bedrock-centric RAG analytics.

Never invents rates. Embedding and storage USD stay MISSING without verified
Pricing/CUR evidence. RAG-context USD uses FinOps invocation pricing only when
a model id and catalog are supplied.
"""

from __future__ import annotations

from collections import defaultdict

from aws_ops_daemon.finops.models import PriceAvailability
from aws_ops_daemon.finops.pricing.catalog import PricingCatalog
from aws_ops_daemon.finops.pricing.semantics import estimate_invocation_cost
from aws_ops_daemon.rag.models import (
    DataSourceProfile,
    EmbeddingCostEstimate,
    IngestionAnalytics,
    KnowledgeBaseCostAttribution,
    KnowledgeBaseProfile,
    RetrievalPassiveStats,
)
from aws_ops_daemon.schemas.common import MissingDataState
from aws_ops_daemon.storage_opt.models import KnowledgeBaseStorageAttribution


def extract_embedding_model_id(arn: str | None) -> str | None:
    if not arn:
        return None
    # arn:aws:bedrock:region::foundation-model/amazon.titan-embed-text-v2:0
    if "/foundation-model/" in arn:
        return arn.split("/foundation-model/", 1)[1]
    if ":inference-profile/" in arn:
        return arn.split(":inference-profile/", 1)[1]
    if "/" in arn:
        return arn.rsplit("/", 1)[-1]
    return arn


def build_kb_cost_attributions(
    *,
    knowledge_bases: list[KnowledgeBaseProfile],
    data_sources: list[DataSourceProfile],
    embedding_costs: list[EmbeddingCostEstimate],
    retrieval_stats: list[RetrievalPassiveStats],
    ingestion_analytics: list[IngestionAnalytics],
    storage_by_kb: dict[str, KnowledgeBaseStorageAttribution] | None = None,
    pricing_catalog: PricingCatalog | None = None,
    inference_model_id: str | None = None,
    default_region: str = "us-east-1",
) -> list[KnowledgeBaseCostAttribution]:
    storage_by_kb = storage_by_kb or {}
    embed_by_kb = {c.knowledge_base_id: c for c in embedding_costs}
    retrieval_by_kb: dict[str, list[RetrievalPassiveStats]] = defaultdict(list)
    for row in retrieval_stats:
        if row.knowledge_base_id:
            retrieval_by_kb[row.knowledge_base_id].append(row)
    parsing_by_kb: dict[str, str | None] = {}
    for ds in data_sources:
        parsing_by_kb.setdefault(ds.knowledge_base_id, ds.parsing_strategy)
    for kb in knowledge_bases:
        if kb.parsing_strategy:
            parsing_by_kb[kb.knowledge_base_id] = kb.parsing_strategy

    attributions: list[KnowledgeBaseCostAttribution] = []
    kb_ids = {kb.knowledge_base_id for kb in knowledge_bases} | set(embed_by_kb) | set(
        retrieval_by_kb
    )
    profiles = {kb.knowledge_base_id: kb for kb in knowledge_bases}

    for kb_id in sorted(kb_ids):
        profile = profiles.get(kb_id)
        embed = embed_by_kb.get(kb_id)
        stats = retrieval_by_kb.get(kb_id) or []
        storage = storage_by_kb.get(kb_id)
        avg_tokens = _avg([s.avg_rag_context_tokens for s in stats if s.avg_rag_context_tokens is not None])
        requests = sum(float(s.retrieval_requests or 0) for s in stats) or None

        rag_usd, rag_status, rag_notes = _estimate_rag_context_usd(
            catalog=pricing_catalog,
            model_id=inference_model_id,
            region=(profile.region if profile else default_region),
            avg_tokens=avg_tokens,
            requests=requests,
        )
        embed_usd = embed.estimated_usd if embed else None
        embed_status = embed.status if embed else MissingDataState.MISSING
        storage_usd = storage.estimated_storage_usd if storage else None
        storage_status = storage.cost_status if storage else MissingDataState.MISSING

        components = [
            v
            for v, status in (
                (embed_usd, embed_status),
                (rag_usd, rag_status),
                (storage_usd, storage_status),
            )
            if v is not None and status == MissingDataState.AVAILABLE
        ]
        total = sum(components) if components else None
        attribution_status = (
            MissingDataState.AVAILABLE
            if components and len(components) == 3
            else MissingDataState.PARTIAL
            if components
            else MissingDataState.MISSING
        )
        attributions.append(
            KnowledgeBaseCostAttribution(
                knowledge_base_id=kb_id,
                embedding_model_id=(
                    (embed.embedding_model_id if embed else None)
                    or extract_embedding_model_id(
                        embed.embedding_model_arn if embed else (profile.embedding_model_arn if profile else None)
                    )
                ),
                parsing_strategy=parsing_by_kb.get(kb_id) or (profile.parsing_strategy if profile else None),
                chunking_strategy=(profile.chunking_strategy.value if profile else None),
                chunk_max_tokens=profile.chunk_max_tokens if profile else None,
                chunk_overlap_percentage=profile.chunk_overlap_percentage if profile else None,
                embedding_units=embed.estimated_units if embed else None,
                embedding_estimated_usd=embed_usd,
                embedding_cost_status=embed_status,
                avg_rag_context_tokens=avg_tokens,
                retrieval_requests=requests,
                rag_context_estimated_usd=rag_usd,
                rag_context_cost_status=rag_status,
                associated_s3_bytes=storage.associated_s3_bytes if storage else None,
                associated_vector_bytes=storage.associated_vector_bytes if storage else None,
                associated_storage_estimated_usd=storage_usd,
                associated_storage_cost_status=storage_status,
                total_attributed_estimated_usd=total,
                attribution_status=attribution_status,
                evidence={
                    "rag_context_notes": rag_notes,
                    "ingestion_rows": sum(
                        1 for row in ingestion_analytics if row.knowledge_base_id == kb_id
                    ),
                },
            )
        )
    return attributions


def enrich_embedding_costs_with_pricing(
    costs: list[EmbeddingCostEstimate],
    catalog: PricingCatalog | None,
    *,
    default_region: str,
    knowledge_bases: list[KnowledgeBaseProfile],
) -> list[EmbeddingCostEstimate]:
    """Attempt verified embedding rates; keep MISSING when Pricing lacks units."""
    if catalog is None:
        return [
            c.model_copy(
                update={
                    "embedding_model_id": c.embedding_model_id
                    or extract_embedding_model_id(c.embedding_model_arn)
                }
            )
            for c in costs
        ]
    regions = {kb.knowledge_base_id: kb.region for kb in knowledge_bases}
    updated: list[EmbeddingCostEstimate] = []
    for cost in costs:
        model_id = cost.embedding_model_id or extract_embedding_model_id(cost.embedding_model_arn)
        region = regions.get(cost.knowledge_base_id, default_region)
        # Document-proxy units are not Pricing token units — never invent a conversion.
        updated.append(
            cost.model_copy(
                update={
                    "embedding_model_id": model_id,
                    "estimated_usd": None,
                    "status": MissingDataState.MISSING,
                    "notes": (
                        f"Embedding USD withheld: units are document proxies "
                        f"(indexed+modified={cost.estimated_units}); verified token rates for "
                        f"model={model_id} region={region} require tokenized embedding volume."
                    ),
                }
            )
        )
    return updated


def _estimate_rag_context_usd(
    *,
    catalog: PricingCatalog | None,
    model_id: str | None,
    region: str,
    avg_tokens: float | None,
    requests: float | None,
) -> tuple[float | None, MissingDataState, str]:
    if catalog is None or not model_id or avg_tokens is None or requests is None:
        return None, MissingDataState.MISSING, "pricing_catalog_or_model_or_tokens_missing"
    input_tokens = int(max(avg_tokens, 0) * max(requests, 0))
    if input_tokens <= 0:
        return None, MissingDataState.MISSING, "zero_rag_context_tokens"
    estimate = estimate_invocation_cost(
        catalog,
        model_id=model_id,
        region=region,
        input_tokens=input_tokens,
        output_tokens=0,
    )
    if estimate.price_availability != PriceAvailability.VERIFIED or estimate.estimated_usd is None:
        return (
            None,
            MissingDataState.MISSING,
            f"pricing_missing:{','.join(estimate.missing_rate_fields)}",
        )
    # Attribute only the input component when available.
    usd = estimate.input_cost_usd if estimate.input_cost_usd is not None else estimate.estimated_usd
    return usd, MissingDataState.AVAILABLE, "char_share_proxy_via_avg_tokens_x_requests"


def _avg(values: list[float]) -> float | None:
    if not values:
        return None
    return float(sum(values) / len(values))
