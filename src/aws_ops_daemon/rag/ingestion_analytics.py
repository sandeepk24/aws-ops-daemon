"""Analyze ingestion frequency, duration, failures, and document change patterns."""

from __future__ import annotations

from collections import defaultdict

from aws_ops_daemon.config.models import RagSettings
from aws_ops_daemon.rag.cost_attribution import extract_embedding_model_id
from aws_ops_daemon.rag.models import (
    DataSourceProfile,
    EmbeddingCostEstimate,
    IngestionAnalytics,
    IngestionJobRecord,
    IngestionJobStatus,
)
from aws_ops_daemon.schemas.common import MissingDataState


def analyze_ingestion(
    jobs: list[IngestionJobRecord],
    settings: RagSettings,
    *,
    embedding_model_by_kb: dict[str, str | None] | None = None,
    data_sources: list[DataSourceProfile] | None = None,
) -> tuple[list[IngestionAnalytics], list[EmbeddingCostEstimate]]:
    grouped: dict[tuple[str, str], list[IngestionJobRecord]] = defaultdict(list)
    for job in jobs:
        grouped[(job.knowledge_base_id, job.data_source_id)].append(job)

    parsing_by_ds = {
        (ds.knowledge_base_id, ds.data_source_id): ds.parsing_strategy
        for ds in (data_sources or [])
    }

    analytics: list[IngestionAnalytics] = []
    for (kb_id, ds_id), items in grouped.items():
        durations = [j.duration_seconds for j in items if j.duration_seconds is not None]
        started = [j.started_at for j in items if j.started_at is not None]
        frequency = None
        if len(started) >= 2:
            span = max(started) - min(started)
            days = max(span.total_seconds() / 86400.0, 1.0 / 24.0)
            frequency = len(started) / days

        failed_jobs = [j for j in items if j.status == IngestionJobStatus.FAILED]
        # Repeated processing: consecutive/failed retries or repeated modification spikes.
        repeated_failed = max(len(failed_jobs) - 1, 0) if len(failed_jobs) >= 2 else 0
        repeated = sum(
            1
            for job in items
            if (job.documents_modified or 0) >= settings.repeated_modification_threshold
        )
        total_scanned = sum(j.documents_scanned or 0 for j in items)
        total_modified = sum(j.documents_modified or 0 for j in items)
        churn = (total_modified / total_scanned) if total_scanned > 0 else None

        analytics.append(
            IngestionAnalytics(
                knowledge_base_id=kb_id,
                data_source_id=ds_id,
                job_count=len(items),
                failed_job_count=len(failed_jobs),
                repeated_failed_jobs=repeated_failed,
                avg_duration_seconds=(sum(durations) / len(durations)) if durations else None,
                p95_duration_seconds=_percentile(sorted(durations), 95) if durations else None,
                ingestion_frequency_per_day=frequency,
                total_scanned=total_scanned,
                total_indexed=sum(j.documents_indexed or 0 for j in items),
                total_modified=total_modified,
                total_deleted=sum(j.documents_deleted or 0 for j in items),
                total_failed=sum(j.documents_failed or 0 for j in items),
                document_churn_rate=churn,
                repeated_modification_documents=repeated,
                parsing_strategy=parsing_by_ds.get((kb_id, ds_id)),
                evidence={
                    "window_jobs": len(items),
                    "complete_jobs": sum(1 for j in items if j.status == IngestionJobStatus.COMPLETE),
                    "failed_jobs": len(failed_jobs),
                    "failure_reasons": sorted(
                        {
                            reason
                            for job in failed_jobs
                            for reason in job.failure_reasons
                        }
                    )[:20],
                },
            )
        )

    costs: list[EmbeddingCostEstimate] = []
    models = embedding_model_by_kb or {}
    by_kb: dict[str, list[IngestionAnalytics]] = defaultdict(list)
    for row in analytics:
        by_kb[row.knowledge_base_id].append(row)
    for kb_id, rows in by_kb.items():
        units = float(sum(r.total_indexed + r.total_modified for r in rows))
        arn = models.get(kb_id)
        costs.append(
            EmbeddingCostEstimate(
                knowledge_base_id=kb_id,
                embedding_model_arn=arn,
                embedding_model_id=extract_embedding_model_id(arn),
                estimated_units=units if units else None,
                unit_kind="document_proxy",
                estimated_usd=None,
                status=MissingDataState.MISSING,
                notes=(
                    "Embedding USD withheld without verified Pricing API token rates; "
                    f"attributable embedding units(proxy)=indexed+modified documents ({units})"
                ),
            )
        )
    return analytics, costs


def _percentile(ordered: list[float], pct: float) -> float:
    if not ordered:
        return 0.0
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return ordered[low] * (1 - weight) + ordered[high] * weight
