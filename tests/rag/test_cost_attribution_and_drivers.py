"""Tests for KB cost attribution, spend drivers, and inference correlation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.finops.models import ModelPriceRate, PriceAvailability
from aws_ops_daemon.finops.pricing.catalog import PricingCatalog
from aws_ops_daemon.prompts.models import (
    LogSourceKind,
    NormalizedInvocationRecord,
    InvocationOperation,
    UntrustedContentPolicy,
)
from aws_ops_daemon.rag.cost_attribution import (
    build_kb_cost_attributions,
    extract_embedding_model_id,
)
from aws_ops_daemon.rag.inference_correlation import correlate_kb_with_inference
from aws_ops_daemon.rag.ingestion_analytics import analyze_ingestion
from aws_ops_daemon.rag.models import (
    ChunkingStrategy,
    IngestionJobRecord,
    IngestionJobStatus,
    KnowledgeBaseProfile,
    RetrievalPassiveStats,
)
from aws_ops_daemon.rag.recommendations import generate_rag_recommendations
from aws_ops_daemon.rag.service import RagAnalyticsService
from aws_ops_daemon.rag.sources.logs import PassiveRetrievalEvent
from aws_ops_daemon.rag.spend_drivers import identify_spend_drivers
from aws_ops_daemon.schemas.common import MissingDataState
from aws_ops_daemon.storage_opt.kb_attribution import attribute_storage_to_knowledge_bases
from aws_ops_daemon.storage_opt.models import (
    AiS3Resource,
    AiStorageRole,
    S3BucketAnalysis,
    VectorBackendKind,
    VectorBackendProfile,
)
from aws_ops_daemon.config.models import (
    AppConfig,
    AppSettings,
    AwsAccountConfig,
    AwsCollectionSettings,
    AwsSettings,
    FeatureFlags,
    StorageSettings,
)
from pathlib import Path


def test_extract_embedding_model_id_from_arn() -> None:
    assert (
        extract_embedding_model_id(
            "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-embed-text-v2:0"
        )
        == "amazon.titan-embed-text-v2:0"
    )


def test_ingestion_tracks_failures_and_churn() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    jobs = [
        IngestionJobRecord(
            knowledge_base_id="kb1",
            data_source_id="ds1",
            ingestion_job_id="j1",
            status=IngestionJobStatus.FAILED,
            started_at=start,
            documents_scanned=10,
            documents_modified=4,
            documents_failed=2,
            failure_reasons=["PARSE_ERROR"],
        ),
        IngestionJobRecord(
            knowledge_base_id="kb1",
            data_source_id="ds1",
            ingestion_job_id="j2",
            status=IngestionJobStatus.FAILED,
            started_at=start + timedelta(hours=2),
            documents_scanned=10,
            documents_modified=4,
            documents_failed=1,
            failure_reasons=["PARSE_ERROR"],
        ),
    ]
    analytics, costs = analyze_ingestion(jobs, RagSettings(repeated_modification_threshold=3))
    assert analytics[0].failed_job_count == 2
    assert analytics[0].repeated_failed_jobs == 1
    assert analytics[0].document_churn_rate == 0.4
    assert costs[0].embedding_model_id is None


def test_kb_cost_attribution_estimates_rag_context_with_verified_rates() -> None:
    catalog = PricingCatalog(
        catalog_version="t",
        rates=[
            ModelPriceRate(
                catalog_version="t",
                service_code="AmazonBedrock",
                region="us-east-1",
                model_id="anthropic.claude-3-haiku-20240307-v1:0",
                unit="1K input tokens",
                rate_usd=0.25,
                availability=PriceAvailability.VERIFIED,
            ),
            ModelPriceRate(
                catalog_version="t",
                service_code="AmazonBedrock",
                region="us-east-1",
                model_id="anthropic.claude-3-haiku-20240307-v1:0",
                unit="1K output tokens",
                rate_usd=1.25,
                availability=PriceAvailability.VERIFIED,
            ),
        ],
    )
    kbs = [
        KnowledgeBaseProfile(
            knowledge_base_id="kb1",
            account_id="111",
            region="us-east-1",
            embedding_model_arn="arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-embed-text-v2:0",
            chunking_strategy=ChunkingStrategy.FIXED_SIZE,
            chunk_max_tokens=512,
            chunk_overlap_percentage=20,
        )
    ]
    stats = [
        RetrievalPassiveStats(
            knowledge_base_id="kb1",
            retrieval_requests=10,
            avg_rag_context_tokens=1000,
            avg_top_k=20,
            status=MissingDataState.AVAILABLE,
        )
    ]
    attrs = build_kb_cost_attributions(
        knowledge_bases=kbs,
        data_sources=[],
        embedding_costs=[],
        retrieval_stats=stats,
        ingestion_analytics=[],
        pricing_catalog=catalog,
        inference_model_id="anthropic.claude-3-haiku-20240307-v1:0",
    )
    assert len(attrs) == 1
    assert attrs[0].rag_context_cost_status == MissingDataState.AVAILABLE
    assert attrs[0].rag_context_estimated_usd == 2.5  # 10k tokens * $0.25/1k


def test_spend_drivers_and_recommendations_include_projected_savings() -> None:
    settings = RagSettings(large_context_token_threshold=100, excessive_top_k_threshold=10)
    stats = [
        RetrievalPassiveStats(
            knowledge_base_id="kb1",
            avg_rag_context_tokens=5000,
            avg_top_k=20,
            retrieval_requests=5,
            duplicate_chunk_rate=0.3,
            status=MissingDataState.AVAILABLE,
        )
    ]
    attrs = build_kb_cost_attributions(
        knowledge_bases=[
            KnowledgeBaseProfile(
                knowledge_base_id="kb1",
                account_id="1",
                region="us-east-1",
                chunking_strategy=ChunkingStrategy.FIXED_SIZE,
                chunk_max_tokens=600,
                chunk_overlap_percentage=25,
                parsing_strategy="BEDROCK_FOUNDATION_MODEL",
            )
        ],
        data_sources=[],
        embedding_costs=[],
        retrieval_stats=stats,
        ingestion_analytics=[],
    )
    drivers = identify_spend_drivers(
        attributions=attrs,
        retrieval_stats=stats,
        ingestion_analytics=[],
        embedding_costs=[],
        settings=settings,
    )
    assert any(d.driver == "large_retrieved_context" for d in drivers)
    recs = generate_rag_recommendations(
        knowledge_bases=[
            KnowledgeBaseProfile(
                knowledge_base_id="kb1",
                account_id="1",
                region="us-east-1",
                chunking_strategy=ChunkingStrategy.FIXED_SIZE,
                chunk_max_tokens=600,
                chunk_overlap_percentage=25,
                parsing_strategy="BEDROCK_FOUNDATION_MODEL",
            )
        ],
        ingestion_analytics=[],
        retrieval_stats=stats,
        embedding_costs=[],
        evaluations=[],
        settings=settings,
        attributions=attrs,
        spend_drivers=drivers,
    )
    assert recs
    assert all(r.validation_steps for r in recs)
    assert all(r.savings_guaranteed is False for r in recs)
    assert any(r.projected_token_savings_high for r in recs)
    assert any(r.implementation_steps for r in recs)


def test_inference_correlation_joins_on_knowledge_base_id() -> None:
    stats = [
        RetrievalPassiveStats(
            knowledge_base_id="kb1",
            application="checkout",
            avg_rag_context_tokens=2000,
            status=MissingDataState.PARTIAL,
        )
    ]
    records = [
        NormalizedInvocationRecord(
            record_id=f"r{i}",
            request_id=f"req{i}",
            knowledge_base_id="kb1",
            application="checkout",
            model_id="anthropic.claude-3-haiku-20240307-v1:0",
            operation=InvocationOperation.CONVERSE,
            timestamp=datetime.now(UTC),
            input_tokens=3000 + i * 100,
            output_tokens=100,
            rag_context_chars=8000,
            estimated_usd=1.0 + i * 0.2,
            estimated_usd_status=MissingDataState.AVAILABLE,
            source_kind=LogSourceKind.SYNTHETIC,
            content_policy=UntrustedContentPolicy.FINGERPRINT_ONLY,
        )
        for i in range(4)
    ]
    findings = correlate_kb_with_inference(retrieval_stats=stats, prompt_records=records)
    assert findings
    assert findings[0].knowledge_base_id == "kb1"
    assert findings[0].status in {MissingDataState.AVAILABLE, MissingDataState.PARTIAL}


def test_storage_kb_attribution_splits_shared_buckets() -> None:
    attrs = attribute_storage_to_knowledge_bases(
        s3_resources=[
            AiS3Resource(
                bucket_name="docs",
                account_id="1",
                region="us-east-1",
                roles=[AiStorageRole.KNOWLEDGE_BASE_SOURCE],
                linked_knowledge_base_ids=["kb1", "kb2"],
            )
        ],
        bucket_analyses=[
            S3BucketAnalysis(
                bucket_name="docs",
                account_id="1",
                region="us-east-1",
                total_bytes=2000,
            )
        ],
        vector_backends=[
            VectorBackendProfile(
                backend_id="vs1",
                kind=VectorBackendKind.OPENSEARCH_SERVERLESS,
                account_id="1",
                region="us-east-1",
                linked_knowledge_base_ids=["kb1"],
                storage_bytes=5000,
            )
        ],
    )
    by_kb = {a.knowledge_base_id: a for a in attrs}
    assert by_kb["kb1"].associated_s3_bytes == 1000
    assert by_kb["kb2"].associated_s3_bytes == 1000
    assert by_kb["kb1"].associated_vector_bytes == 5000
    assert by_kb["kb1"].cost_status == MissingDataState.MISSING


def test_rag_service_exports_yaml_aligned_metrics(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AWS_OPS_DAEMON_PROMPT_HMAC_KEY", "unit-test-hmac-key")
    config = AppConfig(
        app=AppSettings(name="aws-ops-daemon"),
        storage=StorageSettings(sqlite_path=tmp_path / "rag.sqlite3"),
        aws=AwsSettings(
            default_region="us-east-1",
            accounts=[
                AwsAccountConfig(
                    name="a",
                    account_id="111122223333",
                    role_arn="arn:aws:iam::111122223333:role/readonly",
                    regions=["us-east-1"],
                    enabled=True,
                )
            ],
            collection=AwsCollectionSettings(),
        ),
        features=FeatureFlags(rag_optimization=True),
    )
    config.rag.large_context_token_threshold = 100
    service = RagAnalyticsService(config=config)
    snapshot = service.analyze(
        persist=True,
        synthetic_events=[
            PassiveRetrievalEvent(
                knowledge_base_id="kb1",
                application="checkout",
                top_k=20,
                returned_chunks=8,
                rag_context_tokens=5000,
                duplicate_chunk_count=2,
                retrieval_latency_ms=150,
            )
        ],
    )
    assert "avg_retrieved_context_tokens" in snapshot.metrics
    assert snapshot.metrics["avg_retrieved_context_tokens"] == 5000
    assert snapshot.spend_drivers
    assert snapshot.recommendations
    assert snapshot.labels.get("mutations") == "never"
