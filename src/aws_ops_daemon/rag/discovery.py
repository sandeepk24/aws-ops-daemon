"""Discover Knowledge Bases, data sources, chunking configs, and ingestion jobs.

Read-only: never starts ingestion or RetrieveAndGenerate.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.inventory.discoverers.common import collect_pages
from aws_ops_daemon.rag.api_catalog import assert_rag_operation_allowed
from aws_ops_daemon.rag.chunking import metadata_filtering_supported, parse_chunking_strategy
from aws_ops_daemon.rag.models import (
    ChunkingStrategy,
    DataSourceProfile,
    IngestionJobRecord,
    IngestionJobStatus,
    KnowledgeBaseProfile,
)

LOGGER = logging.getLogger("aws_ops_daemon.rag.discovery")


class KnowledgeBaseDiscovery:
    def __init__(self, settings: RagSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def discover(
        self, target: SessionTarget
    ) -> tuple[list[KnowledgeBaseProfile], list[DataSourceProfile], list[IngestionJobRecord]]:
        if not self._settings.discover_knowledge_bases:
            return [], [], []
        assert_rag_operation_allowed("bedrock-agent", "ListKnowledgeBases")
        assert_rag_operation_allowed("bedrock-agent", "GetKnowledgeBase")
        assert_rag_operation_allowed("bedrock-agent", "ListDataSources")
        assert_rag_operation_allowed("bedrock-agent", "GetDataSource")

        session = self._session_factory.create_target_session(target)
        client = session.client("bedrock-agent", region_name=target.region)

        kbs: list[KnowledgeBaseProfile] = []
        data_sources: list[DataSourceProfile] = []
        jobs: list[IngestionJobRecord] = []

        for summary in collect_pages(client, "ListKnowledgeBases", "knowledgeBaseSummaries"):
            kb_id = summary.get("knowledgeBaseId")
            if not kb_id:
                continue
            details = {}
            try:
                details = (client.get_knowledge_base(knowledgeBaseId=kb_id) or {}).get("knowledgeBase") or {}
            except Exception as exc:
                LOGGER.warning("GetKnowledgeBase failed for %s: %s", kb_id, exc)
                details = {}

            kb_config = details.get("knowledgeBaseConfiguration") or {}
            vector_config = kb_config.get("vectorKnowledgeBaseConfiguration") or {}
            storage = details.get("storageConfiguration") or {}
            storage_type = storage.get("type")
            vector_id = _vector_identifier(storage)

            kb_ds_ids: list[str] = []
            for ds_summary in collect_pages(
                client,
                "ListDataSources",
                "dataSourceSummaries",
                operation_kwargs={"knowledgeBaseId": kb_id},
            ):
                ds_id = ds_summary.get("dataSourceId")
                if not ds_id:
                    continue
                kb_ds_ids.append(str(ds_id))
                ds_details: dict[str, Any] = {}
                try:
                    ds_details = (
                        client.get_data_source(knowledgeBaseId=kb_id, dataSourceId=ds_id) or {}
                    ).get("dataSource") or {}
                except Exception as exc:
                    LOGGER.warning("GetDataSource failed for %s/%s: %s", kb_id, ds_id, exc)
                    ds_details = {}

                vector_ingestion = ds_details.get("vectorIngestionConfiguration") or {}
                strategy, max_tokens, overlap, levels, parsing = parse_chunking_strategy(vector_ingestion)
                ds_config = ds_details.get("dataSourceConfiguration") or {}
                s3_config = ds_config.get("s3Configuration") or {}
                data_sources.append(
                    DataSourceProfile(
                        knowledge_base_id=str(kb_id),
                        data_source_id=str(ds_id),
                        name=ds_details.get("name") or ds_summary.get("name"),
                        status=ds_details.get("status") or ds_summary.get("status"),
                        data_source_type=ds_config.get("type"),
                        parsing_strategy=parsing,
                        chunking_strategy=strategy,
                        chunk_max_tokens=max_tokens,
                        chunk_overlap_percentage=overlap,
                        metadata_configuration={
                            "custom_transformation": bool(
                                vector_ingestion.get("customTransformationConfiguration")
                            ),
                            "context_enrichment": bool(
                                vector_ingestion.get("contextEnrichmentConfiguration")
                            ),
                            "hierarchical_levels": levels,
                        },
                        s3_bucket_arn=s3_config.get("bucketArn"),
                        attributes={
                            "inclusion_prefixes": s3_config.get("inclusionPrefixes") or [],
                        },
                    )
                )

                if self._settings.discover_ingestion_jobs:
                    jobs.extend(
                        self._list_ingestion_jobs(client, knowledge_base_id=str(kb_id), data_source_id=str(ds_id))
                    )

            # Prefer data-source chunking when present; fall back to KB-level unknowns.
            primary_ds = next((d for d in data_sources if d.knowledge_base_id == str(kb_id)), None)
            kbs.append(
                KnowledgeBaseProfile(
                    knowledge_base_id=str(kb_id),
                    name=details.get("name") or summary.get("name"),
                    account_id=target.account.account_id,
                    region=target.region,
                    status=details.get("status") or summary.get("status"),
                    embedding_model_arn=vector_config.get("embeddingModelArn"),
                    storage_type=storage_type,
                    vector_store_identifier=vector_id,
                    metadata_filtering_supported=metadata_filtering_supported(details, {}),
                    parsing_strategy=primary_ds.parsing_strategy if primary_ds else None,
                    chunking_strategy=(
                        primary_ds.chunking_strategy if primary_ds else ChunkingStrategy.UNKNOWN
                    ),
                    chunk_max_tokens=primary_ds.chunk_max_tokens if primary_ds else None,
                    chunk_overlap_percentage=primary_ds.chunk_overlap_percentage if primary_ds else None,
                    hierarchical_levels=(
                        list(primary_ds.metadata_configuration.get("hierarchical_levels") or [])
                        if primary_ds
                        else []
                    ),
                    data_source_ids=kb_ds_ids,
                    attributes={"storage_configuration_type": storage_type},
                )
            )

        return kbs, data_sources, jobs

    def _list_ingestion_jobs(
        self,
        client: Any,
        *,
        knowledge_base_id: str,
        data_source_id: str,
    ) -> list[IngestionJobRecord]:
        assert_rag_operation_allowed("bedrock-agent", "ListIngestionJobs")
        assert_rag_operation_allowed("bedrock-agent", "GetIngestionJob")
        records: list[IngestionJobRecord] = []
        try:
            summaries = list(
                collect_pages(
                    client,
                    "ListIngestionJobs",
                    "ingestionJobSummaries",
                    operation_kwargs={
                        "knowledgeBaseId": knowledge_base_id,
                        "dataSourceId": data_source_id,
                    },
                )
            )
        except Exception as exc:
            LOGGER.warning("ListIngestionJobs failed for %s/%s: %s", knowledge_base_id, data_source_id, exc)
            return []

        for summary in summaries[: self._settings.max_ingestion_jobs_per_data_source]:
            job_id = summary.get("ingestionJobId")
            if not job_id:
                continue
            details = dict(summary)
            try:
                details = (
                    client.get_ingestion_job(
                        knowledgeBaseId=knowledge_base_id,
                        dataSourceId=data_source_id,
                        ingestionJobId=job_id,
                    )
                    or {}
                ).get("ingestionJob") or details
            except Exception as exc:
                LOGGER.warning("GetIngestionJob failed for %s: %s", job_id, exc)

            stats = details.get("statistics") or {}
            started = _parse_dt(details.get("startedAt") or summary.get("startedAt"))
            updated = _parse_dt(details.get("updatedAt") or summary.get("updatedAt"))
            duration = None
            if started and updated:
                duration = max(0.0, (updated - started).total_seconds())
            status_raw = str(details.get("status") or summary.get("status") or "UNKNOWN").upper()
            try:
                status = IngestionJobStatus(status_raw)
            except ValueError:
                status = IngestionJobStatus.UNKNOWN
            failure_reasons = []
            failure = details.get("failureReasons") or []
            if isinstance(failure, list):
                failure_reasons = [str(item) for item in failure]
            records.append(
                IngestionJobRecord(
                    knowledge_base_id=knowledge_base_id,
                    data_source_id=data_source_id,
                    ingestion_job_id=str(job_id),
                    status=status,
                    started_at=started,
                    updated_at=updated,
                    duration_seconds=duration,
                    documents_scanned=_as_int(stats.get("numberOfDocumentsScanned")),
                    documents_indexed=_as_int(stats.get("numberOfDocumentsIndexed") or stats.get("numberOfNewDocumentsIndexed")),
                    documents_modified=_as_int(stats.get("numberOfModifiedDocumentsIndexed")),
                    documents_deleted=_as_int(stats.get("numberOfDocumentsDeleted")),
                    documents_failed=_as_int(stats.get("numberOfDocumentsFailed")),
                    failure_reasons=failure_reasons,
                )
            )
        return records


def _vector_identifier(storage: dict[str, Any]) -> str | None:
    mapping = {
        "OPENSEARCH_SERVERLESS": ("opensearchServerlessConfiguration", "collectionArn"),
        "PINECONE": ("pineconeConfiguration", "connectionString"),
        "RDS": ("rdsConfiguration", "resourceArn"),
        "S3_VECTORS": ("s3VectorsConfiguration", "vectorBucketArn"),
        "REDIS_ENTERPRISE_CLOUD": ("redisEnterpriseCloudConfiguration", "endpoint"),
        "MONGO_DB_ATLAS": ("mongoDbAtlasConfiguration", "endpoint"),
        "NEPTUNE_ANALYTICS": ("neptuneAnalyticsConfiguration", "graphArn"),
    }
    storage_type = storage.get("type")
    if not storage_type or storage_type not in mapping:
        return storage_type
    config_key, id_key = mapping[storage_type]
    config = storage.get(config_key) or {}
    return config.get(id_key) or storage_type


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
