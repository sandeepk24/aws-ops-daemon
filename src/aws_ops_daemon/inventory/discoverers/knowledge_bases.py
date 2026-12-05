"""Discover Knowledge Bases, data sources, vector stores, and associated S3."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from aws_ops_daemon.aws.session import SessionTarget
from aws_ops_daemon.inventory.clients import ReadOnlyClientProxy, RefreshableTargetSession
from aws_ops_daemon.inventory.discoverers.common import (
    collect_pages,
    resource_id,
    safe_list_tags,
    tags_from_list,
)
from aws_ops_daemon.inventory.models import InventoryResource, ResourceKind


def discover_knowledge_bases(
    agent_client: ReadOnlyClientProxy,
    target: SessionTarget,
    session_holder: RefreshableTargetSession,
) -> list[InventoryResource]:
    resources: list[InventoryResource] = []
    seen_vector_keys: set[str] = set()
    seen_s3_keys: set[str] = set()

    for summary in collect_pages(agent_client, "ListKnowledgeBases", "knowledgeBaseSummaries"):
        kb_id = summary.get("knowledgeBaseId")
        if not kb_id:
            continue
        details = {}
        try:
            details = (agent_client.get_knowledge_base(knowledgeBaseId=kb_id) or {}).get(
                "knowledgeBase"
            ) or {}
        except Exception:
            details = {}

        kb_arn = details.get("knowledgeBaseArn") or summary.get("knowledgeBaseArn")
        kb_config = details.get("knowledgeBaseConfiguration") or {}
        vector_config = kb_config.get("vectorKnowledgeBaseConfiguration") or {}
        embedding_model_arn = vector_config.get("embeddingModelArn")
        storage = details.get("storageConfiguration") or {}
        storage_type = storage.get("type")

        kb_resource = InventoryResource(
            resource_id=resource_id(
                ResourceKind.KNOWLEDGE_BASE.value,
                target.account.account_id,
                target.region,
                str(kb_id),
            ),
            kind=ResourceKind.KNOWLEDGE_BASE,
            arn=kb_arn,
            name=details.get("name") or summary.get("name"),
            account_id=target.account.account_id,
            account_name=target.account.name,
            region=target.region,
            service="bedrock-agent",
            status=details.get("status") or summary.get("status"),
            tags=safe_list_tags(agent_client, kb_arn),
            capabilities={
                "embedding_model_arn": embedding_model_arn,
                "storage_type": storage_type,
                "kb_type": kb_config.get("type"),
            },
            attributes={
                "knowledge_base_id": kb_id,
                "role_arn": details.get("roleArn"),
                "storage_configuration": storage,
                "knowledge_base_configuration": kb_config,
            },
        )
        resources.append(kb_resource)

        vector_resources = _vector_store_from_storage(
            storage=storage,
            target=target,
            knowledge_base_id=str(kb_id),
            seen=seen_vector_keys,
        )
        resources.extend(vector_resources)

        for ds_summary in collect_pages(
            agent_client,
            "ListDataSources",
            "dataSourceSummaries",
            operation_kwargs={"knowledgeBaseId": kb_id},
        ):
            data_source_id = ds_summary.get("dataSourceId")
            if not data_source_id:
                continue
            ds_details: dict[str, Any] = {}
            try:
                ds_details = (
                    agent_client.get_data_source(
                        knowledgeBaseId=kb_id,
                        dataSourceId=data_source_id,
                    )
                    or {}
                ).get("dataSource") or {}
            except Exception:
                ds_details = {}

            ds_config = ds_details.get("dataSourceConfiguration") or {}
            s3_config = ds_config.get("s3Configuration") or {}
            resources.append(
                InventoryResource(
                    resource_id=resource_id(
                        ResourceKind.DATA_SOURCE.value,
                        target.account.account_id,
                        target.region,
                        f"{kb_id}:{data_source_id}",
                    ),
                    kind=ResourceKind.DATA_SOURCE,
                    arn=None,
                    name=ds_details.get("name") or ds_summary.get("name"),
                    account_id=target.account.account_id,
                    account_name=target.account.name,
                    region=target.region,
                    service="bedrock-agent",
                    status=ds_details.get("status") or ds_summary.get("status"),
                    attributes={
                        "knowledge_base_id": kb_id,
                        "data_source_id": data_source_id,
                        "data_source_type": ds_config.get("type"),
                        "s3_bucket_arn": s3_config.get("bucketArn"),
                        "s3_inclusion_prefixes": s3_config.get("inclusionPrefixes") or [],
                        "bucket_owner_account_id": s3_config.get("bucketOwnerAccountId"),
                    },
                )
            )
            resources.extend(
                _s3_resources_from_bucket_arn(
                    bucket_arn=s3_config.get("bucketArn"),
                    prefixes=s3_config.get("inclusionPrefixes") or [],
                    target=target,
                    session_holder=session_holder,
                    seen=seen_s3_keys,
                    knowledge_base_id=str(kb_id),
                    data_source_id=str(data_source_id),
                )
            )

    resources.extend(_list_opensearch_serverless_collections(session_holder, target, seen_vector_keys))
    resources.extend(_list_s3_vector_buckets(session_holder, target, seen_vector_keys))
    return resources


def _vector_store_from_storage(
    *,
    storage: dict[str, Any],
    target: SessionTarget,
    knowledge_base_id: str,
    seen: set[str],
) -> list[InventoryResource]:
    storage_type = storage.get("type")
    if not storage_type:
        return []

    mapping = {
        "OPENSEARCH_SERVERLESS": ("opensearchServerlessConfiguration", "collectionArn"),
        "OPENSEARCH_MANAGED_CLUSTER": ("opensearchManagedClusterConfiguration", "domainArn"),
        "PINECONE": ("pineconeConfiguration", "connectionString"),
        "REDIS_ENTERPRISE_CLOUD": ("redisEnterpriseCloudConfiguration", "endpoint"),
        "RDS": ("rdsConfiguration", "resourceArn"),
        "MONGO_DB_ATLAS": ("mongoDbAtlasConfiguration", "endpoint"),
        "NEPTUNE_ANALYTICS": ("neptuneAnalyticsConfiguration", "graphArn"),
        "S3_VECTORS": ("s3VectorsConfiguration", "vectorBucketArn"),
    }
    config_key, id_key = mapping.get(storage_type, (None, None))
    config = storage.get(config_key or "") or {}
    identifier = config.get(id_key) if id_key else None
    if not identifier:
        identifier = f"{knowledge_base_id}:{storage_type}"
    key = f"{storage_type}:{identifier}"
    if key in seen:
        return []
    seen.add(key)

    kind = (
        ResourceKind.OPENSEARCH_SERVERLESS_COLLECTION
        if storage_type == "OPENSEARCH_SERVERLESS"
        else ResourceKind.VECTOR_STORE
    )
    return [
        InventoryResource(
            resource_id=resource_id(
                kind.value,
                target.account.account_id,
                target.region,
                str(identifier),
            ),
            kind=kind,
            arn=identifier if str(identifier).startswith("arn:") else None,
            name=str(identifier),
            account_id=target.account.account_id,
            account_name=target.account.name,
            region=target.region,
            service="bedrock-agent",
            attributes={
                "storage_type": storage_type,
                "configuration": config,
                "linked_knowledge_base_id": knowledge_base_id,
            },
        )
    ]


def _s3_resources_from_bucket_arn(
    *,
    bucket_arn: str | None,
    prefixes: list[str],
    target: SessionTarget,
    session_holder: RefreshableTargetSession,
    seen: set[str],
    knowledge_base_id: str,
    data_source_id: str,
) -> list[InventoryResource]:
    if not bucket_arn:
        return []
    bucket_name = _bucket_name_from_arn(bucket_arn)
    if not bucket_name:
        return []

    resources: list[InventoryResource] = []
    bucket_key = f"bucket:{bucket_name}"
    if bucket_key not in seen:
        seen.add(bucket_key)
        tags: dict[str, str] = {}
        try:
            s3 = session_holder.client("s3")
            tag_response = s3.get_bucket_tagging(Bucket=bucket_name)
            tags = tags_from_list(tag_response.get("TagSet"))
        except Exception:
            tags = {}
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.S3_BUCKET.value,
                    target.account.account_id,
                    target.region,
                    bucket_name,
                ),
                kind=ResourceKind.S3_BUCKET,
                arn=bucket_arn if bucket_arn.startswith("arn:") else f"arn:aws:s3:::{bucket_name}",
                name=bucket_name,
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="s3",
                tags=tags,
                attributes={
                    "linked_knowledge_base_id": knowledge_base_id,
                    "linked_data_source_id": data_source_id,
                },
            )
        )

    for prefix in prefixes:
        prefix_key = f"prefix:{bucket_name}:{prefix}"
        if prefix_key in seen:
            continue
        seen.add(prefix_key)
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.S3_PREFIX.value,
                    target.account.account_id,
                    target.region,
                    f"{bucket_name}/{prefix}",
                ),
                kind=ResourceKind.S3_PREFIX,
                arn=f"arn:aws:s3:::{bucket_name}/{prefix}",
                name=prefix,
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="s3",
                attributes={
                    "bucket_name": bucket_name,
                    "prefix": prefix,
                    "linked_knowledge_base_id": knowledge_base_id,
                    "linked_data_source_id": data_source_id,
                },
            )
        )
    return resources


def _list_opensearch_serverless_collections(
    session_holder: RefreshableTargetSession,
    target: SessionTarget,
    seen: set[str],
) -> list[InventoryResource]:
    try:
        client = session_holder.client("opensearchserverless")
        summaries = collect_pages(client, "ListCollections", "collectionSummaries")
    except Exception:
        return []

    ids = [item.get("id") for item in summaries if item.get("id")]
    details_by_id: dict[str, dict[str, Any]] = {}
    if ids:
        try:
            # BatchGetCollection accepts up to a modest batch; chunk defensively.
            for offset in range(0, len(ids), 100):
                batch = ids[offset : offset + 100]
                response = client.batch_get_collection(ids=batch)
                for detail in response.get("collectionDetails") or []:
                    if detail.get("id"):
                        details_by_id[str(detail["id"])] = detail
        except Exception:
            details_by_id = {}

    resources: list[InventoryResource] = []
    for summary in summaries:
        collection_id = summary.get("id") or summary.get("arn")
        if not collection_id:
            continue
        key = f"OPENSEARCH_SERVERLESS:{summary.get('arn') or collection_id}"
        if key in seen:
            continue
        seen.add(key)
        detail = details_by_id.get(str(summary.get("id") or ""), {})
        arn = detail.get("arn") or summary.get("arn")
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.OPENSEARCH_SERVERLESS_COLLECTION.value,
                    target.account.account_id,
                    target.region,
                    str(collection_id),
                ),
                kind=ResourceKind.OPENSEARCH_SERVERLESS_COLLECTION,
                arn=arn,
                name=detail.get("name") or summary.get("name"),
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="opensearchserverless",
                status=detail.get("status") or summary.get("status"),
                tags=safe_list_tags(client, arn),
                attributes={
                    "collection_id": collection_id,
                    "collection_type": detail.get("type") or summary.get("type"),
                },
            )
        )
    return resources


def _list_s3_vector_buckets(
    session_holder: RefreshableTargetSession,
    target: SessionTarget,
    seen: set[str],
) -> list[InventoryResource]:
    try:
        client = session_holder.client("s3vectors")
        buckets = collect_pages(client, "ListVectorBuckets", "vectorBuckets")
    except Exception:
        return []

    resources: list[InventoryResource] = []
    for item in buckets:
        arn = item.get("vectorBucketArn") or item.get("arn")
        name = item.get("vectorBucketName") or item.get("name")
        identifier = arn or name
        if not identifier:
            continue
        key = f"S3_VECTORS:{identifier}"
        if key in seen:
            continue
        seen.add(key)
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.VECTOR_STORE.value,
                    target.account.account_id,
                    target.region,
                    str(identifier),
                ),
                kind=ResourceKind.VECTOR_STORE,
                arn=arn if arn and str(arn).startswith("arn:") else None,
                name=name,
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="s3vectors",
                attributes={"storage_type": "S3_VECTORS", "raw": item},
            )
        )
    return resources


def _bucket_name_from_arn(bucket_arn: str) -> str | None:
    if bucket_arn.startswith("arn:aws:s3:::"):
        return bucket_arn.split(":::", 1)[1].split("/", 1)[0]
    if bucket_arn.startswith("s3://"):
        return urlparse(bucket_arn).netloc or None
    if "/" not in bucket_arn and ":" not in bucket_arn:
        return bucket_arn
    return None
