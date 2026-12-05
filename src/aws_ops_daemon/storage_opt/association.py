"""Identify S3 and vector resources associated with AI workloads."""

from __future__ import annotations

from collections import defaultdict
from typing import Any
from urllib.parse import urlparse

from aws_ops_daemon.config.models import StorageOptimizationSettings
from aws_ops_daemon.inventory.models import InventoryResource, ResourceKind
from aws_ops_daemon.storage_opt.models import AiS3Resource, AiStorageRole, VectorBackendKind, VectorBackendProfile


def associate_ai_storage_resources(
    resources: list[InventoryResource],
    settings: StorageOptimizationSettings,
    *,
    invocation_log_buckets: list[tuple[str, str | None, str, str]] | None = None,
) -> tuple[list[AiS3Resource], list[VectorBackendProfile]]:
    """Build AI-linked S3 and vector backend profiles from inventory (+ optional log buckets).

    ``invocation_log_buckets`` entries are ``(bucket, prefix, account_id, region)``.
    """
    by_key: dict[tuple[str, str | None], AiS3Resource] = {}
    vectors: dict[str, VectorBackendProfile] = {}

    for resource in resources:
        if resource.kind == ResourceKind.S3_BUCKET and settings.include_knowledge_base_buckets:
            bucket = resource.name or _bucket_from_arn(resource.arn)
            if not bucket:
                continue
            key = (bucket, None)
            item = by_key.get(key) or AiS3Resource(
                bucket_name=bucket,
                account_id=resource.account_id,
                region=resource.region,
                inventory_resource_id=resource.resource_id,
            )
            _add_role(item, AiStorageRole.KNOWLEDGE_BASE_SOURCE)
            kb_id = resource.attributes.get("linked_knowledge_base_id")
            if kb_id:
                _append_unique(item.linked_knowledge_base_ids, str(kb_id))
            ds_id = resource.attributes.get("linked_data_source_id")
            if ds_id:
                _append_unique(item.linked_data_source_ids, str(ds_id))
            by_key[key] = item

        elif resource.kind == ResourceKind.S3_PREFIX and settings.include_knowledge_base_buckets:
            bucket = str(resource.attributes.get("bucket_name") or "")
            prefix = str(resource.attributes.get("prefix") or resource.name or "")
            if not bucket:
                continue
            key = (bucket, prefix or None)
            item = by_key.get(key) or AiS3Resource(
                bucket_name=bucket,
                prefix=prefix or None,
                account_id=resource.account_id,
                region=resource.region,
                inventory_resource_id=resource.resource_id,
            )
            _add_role(item, AiStorageRole.KNOWLEDGE_BASE_SOURCE)
            _add_role(item, AiStorageRole.RAG_APPLICATION)
            kb_id = resource.attributes.get("linked_knowledge_base_id")
            if kb_id:
                _append_unique(item.linked_knowledge_base_ids, str(kb_id))
            ds_id = resource.attributes.get("linked_data_source_id")
            if ds_id:
                _append_unique(item.linked_data_source_ids, str(ds_id))
            by_key[key] = item

        elif resource.kind == ResourceKind.DATA_SOURCE and settings.include_knowledge_base_buckets:
            bucket_arn = resource.attributes.get("s3_bucket_arn")
            bucket = _bucket_from_arn(str(bucket_arn) if bucket_arn else None)
            if not bucket:
                continue
            prefixes = resource.attributes.get("s3_inclusion_prefixes") or [None]
            if not prefixes:
                prefixes = [None]
            for prefix in prefixes:
                key = (bucket, str(prefix) if prefix else None)
                item = by_key.get(key) or AiS3Resource(
                    bucket_name=bucket,
                    prefix=str(prefix) if prefix else None,
                    account_id=resource.account_id,
                    region=resource.region,
                )
                _add_role(item, AiStorageRole.KNOWLEDGE_BASE_SOURCE)
                kb_id = resource.attributes.get("knowledge_base_id")
                if kb_id:
                    _append_unique(item.linked_knowledge_base_ids, str(kb_id))
                ds_id = resource.attributes.get("data_source_id")
                if ds_id:
                    _append_unique(item.linked_data_source_ids, str(ds_id))
                by_key[key] = item

        elif resource.kind in {
            ResourceKind.OPENSEARCH_SERVERLESS_COLLECTION,
            ResourceKind.VECTOR_STORE,
        }:
            profile = _vector_from_inventory(resource)
            existing = vectors.get(profile.backend_id)
            if existing:
                for kb in profile.linked_knowledge_base_ids:
                    _append_unique(existing.linked_knowledge_base_ids, kb)
            else:
                vectors[profile.backend_id] = profile

        elif settings.include_agentcore_linked_storage and resource.kind in {
            ResourceKind.AGENTCORE_RUNTIME,
            ResourceKind.AGENTCORE_GATEWAY,
            ResourceKind.AGENTCORE_MEMORY,
        }:
            # AgentCore resources may reference S3 via attributes; capture when present.
            for bucket, prefix in _agentcore_s3_hints(resource.attributes):
                key = (bucket, prefix)
                item = by_key.get(key) or AiS3Resource(
                    bucket_name=bucket,
                    prefix=prefix,
                    account_id=resource.account_id,
                    region=resource.region,
                    inventory_resource_id=resource.resource_id,
                )
                _add_role(item, AiStorageRole.AGENTCORE)
                _append_unique(item.linked_application_ids, resource.resource_id)
                by_key[key] = item

    if settings.include_invocation_log_buckets:
        for bucket, prefix, account_id, region in invocation_log_buckets or []:
            key = (bucket, prefix)
            item = by_key.get(key) or AiS3Resource(
                bucket_name=bucket,
                prefix=prefix,
                account_id=account_id,
                region=region,
            )
            _add_role(item, AiStorageRole.INVOCATION_LOGS)
            by_key[key] = item

    return list(by_key.values()), list(vectors.values())


def find_overlapping_knowledge_base_datasets(
    s3_resources: list[AiS3Resource],
    vector_backends: list[VectorBackendProfile],
) -> list[dict[str, Any]]:
    """Return raw overlap candidates (bucket/prefix or shared vector backend)."""
    overlaps: list[dict[str, Any]] = []
    bucket_kbs: dict[str, set[str]] = defaultdict(set)
    prefix_kbs: dict[tuple[str, str], set[str]] = defaultdict(set)
    for resource in s3_resources:
        for kb in resource.linked_knowledge_base_ids:
            bucket_kbs[resource.bucket_name].add(kb)
            if resource.prefix:
                prefix_kbs[(resource.bucket_name, resource.prefix)].add(kb)

    for bucket, kbs in bucket_kbs.items():
        if len(kbs) >= 2:
            overlaps.append(
                {
                    "shared_bucket": bucket,
                    "knowledge_base_ids": sorted(kbs),
                    "shared_prefixes": sorted(
                        prefix for (b, prefix), ids in prefix_kbs.items() if b == bucket and len(ids) >= 2
                    ),
                    "kind": "s3",
                }
            )

    for backend in vector_backends:
        if len(backend.linked_knowledge_base_ids) >= 2:
            overlaps.append(
                {
                    "shared_vector_backend_id": backend.backend_id,
                    "knowledge_base_ids": sorted(backend.linked_knowledge_base_ids),
                    "kind": "vector",
                }
            )
    return overlaps


def _vector_from_inventory(resource: InventoryResource) -> VectorBackendProfile:
    storage_type = str(resource.attributes.get("storage_type") or "").upper()
    kind = VectorBackendKind.OTHER
    if resource.kind == ResourceKind.OPENSEARCH_SERVERLESS_COLLECTION or storage_type == "OPENSEARCH_SERVERLESS":
        kind = VectorBackendKind.OPENSEARCH_SERVERLESS
    elif storage_type == "OPENSEARCH_MANAGED_CLUSTER":
        kind = VectorBackendKind.OPENSEARCH_MANAGED
    elif storage_type == "RDS":
        kind = VectorBackendKind.AURORA_POSTGRESQL
    elif storage_type == "S3_VECTORS":
        kind = VectorBackendKind.S3_VECTORS

    linked = []
    kb = resource.attributes.get("linked_knowledge_base_id")
    if kb:
        linked.append(str(kb))
    return VectorBackendProfile(
        backend_id=resource.resource_id,
        kind=kind,
        name=resource.name,
        account_id=resource.account_id,
        region=resource.region,
        arn=resource.arn,
        linked_knowledge_base_ids=linked,
        evidence={"source": "inventory", "storage_type": storage_type or None},
    )


def _agentcore_s3_hints(attributes: dict[str, Any]) -> list[tuple[str, str | None]]:
    found: list[tuple[str, str | None]] = []
    for key in ("s3_bucket", "bucket_name", "artifact_bucket", "memory_s3_bucket"):
        value = attributes.get(key)
        if value:
            found.append((str(value), None))
    s3_uri = attributes.get("s3_uri") or attributes.get("artifact_uri")
    if isinstance(s3_uri, str) and s3_uri.startswith("s3://"):
        parsed = urlparse(s3_uri)
        bucket = parsed.netloc
        prefix = parsed.path.lstrip("/") or None
        if bucket:
            found.append((bucket, prefix))
    return found


def _bucket_from_arn(arn: str | None) -> str | None:
    if not arn:
        return None
    if arn.startswith("arn:aws:s3:::"):
        return arn.split(":::", 1)[1].split("/", 1)[0]
    if arn.startswith("s3://"):
        return urlparse(arn).netloc or None
    if "/" not in arn and ":" not in arn:
        return arn
    return None


def _add_role(resource: AiS3Resource, role: AiStorageRole) -> None:
    if role not in resource.roles:
        resource.roles.append(role)


def _append_unique(values: list[str], item: str) -> None:
    if item not in values:
        values.append(item)
