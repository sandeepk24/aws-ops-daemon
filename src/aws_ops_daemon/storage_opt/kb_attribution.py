"""Attribute S3 and vector storage bytes to Knowledge Bases (no AWS mutations)."""

from __future__ import annotations

from collections import defaultdict

from aws_ops_daemon.schemas.common import MissingDataState
from aws_ops_daemon.storage_opt.models import (
    AiS3Resource,
    KnowledgeBaseStorageAttribution,
    S3BucketAnalysis,
    VectorBackendProfile,
)


def attribute_storage_to_knowledge_bases(
    *,
    s3_resources: list[AiS3Resource],
    bucket_analyses: list[S3BucketAnalysis],
    vector_backends: list[VectorBackendProfile],
) -> list[KnowledgeBaseStorageAttribution]:
    bytes_by_bucket = {
        a.bucket_name: float(a.total_bytes) for a in bucket_analyses if a.total_bytes is not None
    }

    buckets_by_kb: dict[str, set[str]] = defaultdict(set)
    for resource in s3_resources:
        for kb_id in resource.linked_knowledge_base_ids:
            buckets_by_kb[kb_id].add(resource.bucket_name)

    s3_by_kb: dict[str, float] = defaultdict(float)
    for kb_id, buckets in buckets_by_kb.items():
        for bucket in buckets:
            if bucket not in bytes_by_bucket:
                continue
            sharers = sum(1 for other_buckets in buckets_by_kb.values() if bucket in other_buckets)
            s3_by_kb[kb_id] += bytes_by_bucket[bucket] / max(sharers, 1)

    vector_by_kb: dict[str, float] = defaultdict(float)
    backends_by_kb: dict[str, set[str]] = defaultdict(set)
    for backend in vector_backends:
        for kb_id in backend.linked_knowledge_base_ids:
            backends_by_kb[kb_id].add(backend.backend_id)
            if backend.storage_bytes is not None:
                sharers = max(len(backend.linked_knowledge_base_ids), 1)
                vector_by_kb[kb_id] += float(backend.storage_bytes) / sharers

    kb_ids = set(s3_by_kb) | set(vector_by_kb) | set(buckets_by_kb) | set(backends_by_kb)
    attributions: list[KnowledgeBaseStorageAttribution] = []
    for kb_id in sorted(kb_ids):
        s3_bytes = s3_by_kb.get(kb_id)
        vector_bytes = vector_by_kb.get(kb_id)
        attributions.append(
            KnowledgeBaseStorageAttribution(
                knowledge_base_id=kb_id,
                associated_s3_bytes=s3_bytes if s3_bytes else None,
                associated_vector_bytes=vector_bytes if vector_bytes else None,
                associated_s3_buckets=sorted(buckets_by_kb.get(kb_id) or []),
                vector_backend_ids=sorted(backends_by_kb.get(kb_id) or []),
                estimated_storage_usd=None,
                cost_status=MissingDataState.MISSING,
                notes=(
                    "Storage USD withheld without verified S3/vector Pricing or CUR rates; "
                    "byte attribution is split across shared Knowledge Bases."
                ),
                evidence={
                    "s3_bytes_status": "available" if s3_bytes else "missing",
                    "vector_bytes_status": "available" if vector_bytes else "missing",
                },
            )
        )
    return attributions
