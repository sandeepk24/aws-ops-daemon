from datetime import UTC, datetime, timedelta

from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.rag.ingestion_analytics import analyze_ingestion
from aws_ops_daemon.rag.models import (
    ChunkingStrategy,
    IngestionJobRecord,
    IngestionJobStatus,
    KnowledgeBaseProfile,
)
from aws_ops_daemon.rag.passive import analyze_passive_retrieval
from aws_ops_daemon.rag.recommendations import generate_rag_recommendations
from aws_ops_daemon.rag.sources.logs import PassiveRetrievalEvent, parse_retrieval_log_message
from aws_ops_daemon.schemas.common import MissingDataState


def test_ingestion_analytics_aggregates_document_stats() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    jobs = [
        IngestionJobRecord(
            knowledge_base_id="kb1",
            data_source_id="ds1",
            ingestion_job_id="j1",
            status=IngestionJobStatus.COMPLETE,
            started_at=start,
            updated_at=start + timedelta(minutes=5),
            duration_seconds=300.0,
            documents_scanned=10,
            documents_indexed=4,
            documents_modified=5,
            documents_deleted=1,
            documents_failed=0,
        ),
        IngestionJobRecord(
            knowledge_base_id="kb1",
            data_source_id="ds1",
            ingestion_job_id="j2",
            status=IngestionJobStatus.COMPLETE,
            started_at=start + timedelta(days=1),
            updated_at=start + timedelta(days=1, minutes=2),
            duration_seconds=120.0,
            documents_scanned=3,
            documents_indexed=0,
            documents_modified=3,
            documents_deleted=0,
            documents_failed=1,
        ),
    ]
    analytics, costs = analyze_ingestion(
        jobs, RagSettings(), embedding_model_by_kb={"kb1": "arn:model"}
    )
    assert len(analytics) == 1
    row = analytics[0]
    assert row.total_scanned == 13
    assert row.total_modified == 8
    assert row.total_failed == 1
    assert row.repeated_modification_documents == 2
    assert costs[0].estimated_units == 12.0
    assert costs[0].status == MissingDataState.MISSING


def test_parse_retrieval_log_and_passive_stats() -> None:
    event = parse_retrieval_log_message(
        """
        {
          "knowledgeBaseId": "kb1",
          "numberOfResults": 5,
          "retrievalResults": [
            {"metadata": {"x-amz-bedrock-kb-chunk-id": "c1"}, "content": "alpha beta"},
            {"metadata": {"x-amz-bedrock-kb-chunk-id": "c1"}, "content": "alpha beta"},
            {"metadata": {"x-amz-bedrock-kb-chunk-id": "c2"}, "content": "gamma"}
          ]
        }
        """
    )
    assert event is not None
    assert event.knowledge_base_id == "kb1"
    assert event.top_k == 5
    assert event.returned_chunks == 3
    assert event.duplicate_chunk_count == 1
    assert event.rag_context_tokens is not None

    stats = analyze_passive_retrieval(
        [event],
        {"kb1": {"invocations": 10.0, "error_count": 1.0, "latency_ms": 120.0}},
        RagSettings(),
    )
    assert len(stats) == 1
    assert stats[0].duplicate_chunk_rate == 1 / 3
    assert stats[0].retrieval_requests == 10.0


def test_recommendations_include_validation_steps() -> None:
    settings = RagSettings(large_context_token_threshold=100)
    stats = analyze_passive_retrieval(
        [
            PassiveRetrievalEvent(
                knowledge_base_id="kb1",
                empty_result=True,
                rag_context_tokens=5000,
                top_k=20,
                returned_chunks=20,
                duplicate_chunk_count=8,
            )
        ],
        {},
        settings,
    )
    recs = generate_rag_recommendations(
        knowledge_bases=[
            KnowledgeBaseProfile(
                knowledge_base_id="kb1",
                account_id="123",
                region="us-east-1",
                chunking_strategy=ChunkingStrategy.FIXED_SIZE,
                chunk_max_tokens=600,
                chunk_overlap_percentage=25,
            )
        ],
        ingestion_analytics=[],
        retrieval_stats=stats,
        embedding_costs=[],
        evaluations=[],
        settings=settings,
    )
    assert recs
    assert all(r.validation_steps for r in recs)
    assert all(r.quality_risks for r in recs)
    assert all(r.migration_requirements for r in recs)
