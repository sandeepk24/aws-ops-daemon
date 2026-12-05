"""Build confirmed vs inferred dependency edges for inventory resources."""

from __future__ import annotations

import hashlib
from typing import Iterable

from aws_ops_daemon.inventory.discoverers.common import resource_id
from aws_ops_daemon.inventory.models import (
    DependencyEdge,
    InventoryResource,
    RelationshipConfidence,
    RelationshipType,
    ResourceKind,
)


class DependencyGraphBuilder:
    """Construct a dependency graph from discovered inventory resources."""

    def build(self, resources: Iterable[InventoryResource]) -> tuple[list[InventoryResource], list[DependencyEdge]]:
        material = list(resources)
        by_arn = {resource.arn: resource for resource in material if resource.arn}
        by_model_id = {
            str(resource.attributes.get("model_id")): resource
            for resource in material
            if resource.kind == ResourceKind.FOUNDATION_MODEL and resource.attributes.get("model_id")
        }
        by_kb_id = {
            str(resource.attributes.get("knowledge_base_id")): resource
            for resource in material
            if resource.kind == ResourceKind.KNOWLEDGE_BASE and resource.attributes.get("knowledge_base_id")
        }

        edges: list[DependencyEdge] = []
        applications: dict[str, InventoryResource] = {}
        synthetics: dict[str, InventoryResource] = {}

        for resource in material:
            resource_edges, created = self._edges_for_resource(
                resource,
                by_arn,
                by_model_id,
                by_kb_id,
            )
            edges.extend(resource_edges)
            for synthetic in created:
                synthetics[synthetic.resource_id] = synthetic
            app_name = _application_tag(resource.tags)
            if app_name:
                app = applications.get(app_name)
                if app is None:
                    app = InventoryResource(
                        resource_id=resource_id(
                            ResourceKind.APPLICATION.value,
                            resource.account_id,
                            resource.region,
                            app_name,
                        ),
                        kind=ResourceKind.APPLICATION,
                        arn=None,
                        name=app_name,
                        account_id=resource.account_id,
                        account_name=resource.account_name,
                        region=resource.region,
                        service="inventory",
                        attributes={"source": "resource_tags"},
                    )
                    applications[app_name] = app
                edges.append(
                    _edge(
                        source=resource,
                        target=app,
                        relationship_type=RelationshipType.OWNED_BY_APPLICATION,
                        confidence=RelationshipConfidence.INFERRED,
                        evidence=f"tag Application={app_name}",
                    )
                )

        enriched = material + list(applications.values()) + list(synthetics.values())
        return enriched, edges

    def _edges_for_resource(
        self,
        resource: InventoryResource,
        by_arn: dict[str, InventoryResource],
        by_model_id: dict[str, InventoryResource],
        by_kb_id: dict[str, InventoryResource],
    ) -> tuple[list[DependencyEdge], list[InventoryResource]]:
        edges: list[DependencyEdge] = []
        synthetics: list[InventoryResource] = []

        if resource.kind == ResourceKind.INFERENCE_PROFILE:
            for model_arn in resource.capabilities.get("model_arns") or []:
                target = by_arn.get(model_arn)
                if target is None:
                    target = _synthetic_model_ref(resource, model_arn)
                    synthetics.append(target)
                edges.append(
                    _edge(
                        source=resource,
                        target=target,
                        relationship_type=RelationshipType.PROFILE_INCLUDES_MODEL,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="GetInferenceProfile.models[].modelArn",
                    )
                )

        if resource.kind == ResourceKind.PROVISIONED_THROUGHPUT:
            for key, rel in (
                ("model_arn", RelationshipType.PROVISIONS_MODEL),
                ("foundation_model_arn", RelationshipType.PROVISIONS_MODEL),
            ):
                model_arn = resource.attributes.get(key)
                if not model_arn:
                    continue
                target = by_arn.get(model_arn)
                if target is None:
                    target = _synthetic_model_ref(resource, model_arn)
                    synthetics.append(target)
                edges.append(
                    _edge(
                        source=resource,
                        target=target,
                        relationship_type=rel,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence=f"ListProvisionedModelThroughputs.{key}",
                    )
                )

        if resource.kind == ResourceKind.BEDROCK_AGENT:
            foundation_model = resource.attributes.get("foundation_model")
            if foundation_model:
                target = by_model_id.get(str(foundation_model)) or by_arn.get(str(foundation_model))
                confidence = (
                    RelationshipConfidence.CONFIRMED if target else RelationshipConfidence.INFERRED
                )
                if target is None:
                    target = _synthetic_model_ref(resource, str(foundation_model))
                    synthetics.append(target)
                edges.append(
                    _edge(
                        source=resource,
                        target=target,
                        relationship_type=RelationshipType.USES_MODEL,
                        confidence=confidence,
                        evidence="GetAgent.foundationModel",
                    )
                )

        if resource.kind == ResourceKind.BEDROCK_AGENT_ALIAS:
            agent_id = resource.attributes.get("agent_id")
            if agent_id:
                agent_resource_id = resource_id(
                    ResourceKind.BEDROCK_AGENT.value,
                    resource.account_id,
                    resource.region,
                    str(agent_id),
                )
                edges.append(
                    DependencyEdge(
                        edge_id=_edge_id(
                            agent_resource_id,
                            resource.resource_id,
                            RelationshipType.HAS_ALIAS,
                        ),
                        source_resource_id=agent_resource_id,
                        target_resource_id=resource.resource_id,
                        relationship_type=RelationshipType.HAS_ALIAS,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="ListAgentAliases.agentId",
                    )
                )

        if resource.kind == ResourceKind.BEDROCK_AGENT_VERSION:
            agent_id = resource.attributes.get("agent_id")
            if agent_id:
                agent_resource_id = resource_id(
                    ResourceKind.BEDROCK_AGENT.value,
                    resource.account_id,
                    resource.region,
                    str(agent_id),
                )
                edges.append(
                    DependencyEdge(
                        edge_id=_edge_id(
                            agent_resource_id,
                            resource.resource_id,
                            RelationshipType.HAS_VERSION,
                        ),
                        source_resource_id=agent_resource_id,
                        target_resource_id=resource.resource_id,
                        relationship_type=RelationshipType.HAS_VERSION,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="ListAgentVersions.agentId",
                    )
                )
            for attached in resource.attributes.get("attached_knowledge_bases") or []:
                kb_id = attached.get("knowledge_base_id")
                if not kb_id:
                    continue
                kb = by_kb_id.get(str(kb_id))
                if kb is None:
                    continue
                edges.append(
                    _edge(
                        source=resource,
                        target=kb,
                        relationship_type=RelationshipType.ATTACHED_KNOWLEDGE_BASE,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="ListAgentKnowledgeBases.knowledgeBaseId",
                    )
                )

        if resource.kind == ResourceKind.KNOWLEDGE_BASE:
            embedding = resource.capabilities.get("embedding_model_arn")
            if embedding:
                target = by_arn.get(str(embedding))
                if target is None:
                    target = _synthetic_model_ref(resource, str(embedding))
                    synthetics.append(target)
                edges.append(
                    _edge(
                        source=resource,
                        target=target,
                        relationship_type=RelationshipType.USES_EMBEDDING_MODEL,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="GetKnowledgeBase.vectorKnowledgeBaseConfiguration.embeddingModelArn",
                    )
                )
            storage = resource.attributes.get("storage_configuration") or {}
            storage_type = storage.get("type")
            linked_vector_id = None
            if storage_type == "OPENSEARCH_SERVERLESS":
                linked_vector_id = (storage.get("opensearchServerlessConfiguration") or {}).get(
                    "collectionArn"
                )
            elif storage_type == "S3_VECTORS":
                linked_vector_id = (storage.get("s3VectorsConfiguration") or {}).get("vectorBucketArn")
            if linked_vector_id:
                vector_resource_id = resource_id(
                    (
                        ResourceKind.OPENSEARCH_SERVERLESS_COLLECTION.value
                        if storage_type == "OPENSEARCH_SERVERLESS"
                        else ResourceKind.VECTOR_STORE.value
                    ),
                    resource.account_id,
                    resource.region,
                    str(linked_vector_id),
                )
                edges.append(
                    DependencyEdge(
                        edge_id=_edge_id(
                            resource.resource_id,
                            vector_resource_id,
                            RelationshipType.STORES_IN_VECTOR_STORE,
                        ),
                        source_resource_id=resource.resource_id,
                        target_resource_id=vector_resource_id,
                        relationship_type=RelationshipType.STORES_IN_VECTOR_STORE,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="GetKnowledgeBase.storageConfiguration",
                    )
                )

        if resource.kind == ResourceKind.DATA_SOURCE:
            kb_id = resource.attributes.get("knowledge_base_id")
            if kb_id and kb_id in by_kb_id:
                edges.append(
                    _edge(
                        source=by_kb_id[str(kb_id)],
                        target=resource,
                        relationship_type=RelationshipType.HAS_DATA_SOURCE,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="ListDataSources.knowledgeBaseId",
                    )
                )
            bucket_arn = resource.attributes.get("s3_bucket_arn")
            if bucket_arn:
                bucket_name = str(bucket_arn).rsplit(":::", 1)[-1].split("/", 1)[0]
                bucket_resource_id = resource_id(
                    ResourceKind.S3_BUCKET.value,
                    resource.account_id,
                    resource.region,
                    bucket_name,
                )
                edges.append(
                    DependencyEdge(
                        edge_id=_edge_id(
                            resource.resource_id,
                            bucket_resource_id,
                            RelationshipType.READS_FROM_S3,
                        ),
                        source_resource_id=resource.resource_id,
                        target_resource_id=bucket_resource_id,
                        relationship_type=RelationshipType.READS_FROM_S3,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="GetDataSource.s3Configuration.bucketArn",
                    )
                )
            for prefix in resource.attributes.get("s3_inclusion_prefixes") or []:
                prefix_resource_id = resource_id(
                    ResourceKind.S3_PREFIX.value,
                    resource.account_id,
                    resource.region,
                    f"{bucket_name}/{prefix}",
                )
                edges.append(
                    DependencyEdge(
                        edge_id=_edge_id(
                            resource.resource_id,
                            prefix_resource_id,
                            RelationshipType.READS_FROM_S3,
                        ),
                        source_resource_id=resource.resource_id,
                        target_resource_id=prefix_resource_id,
                        relationship_type=RelationshipType.READS_FROM_S3,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="GetDataSource.s3Configuration.inclusionPrefixes",
                    )
                )

        if resource.kind == ResourceKind.MODEL_INVOCATION_LOGGING:
            bucket = resource.attributes.get("s3_bucket_name")
            if bucket:
                bucket_resource_id = resource_id(
                    ResourceKind.S3_BUCKET.value,
                    resource.account_id,
                    resource.region,
                    str(bucket),
                )
                edges.append(
                    DependencyEdge(
                        edge_id=_edge_id(
                            resource.resource_id,
                            bucket_resource_id,
                            RelationshipType.LOGS_TO_S3,
                        ),
                        source_resource_id=resource.resource_id,
                        target_resource_id=bucket_resource_id,
                        relationship_type=RelationshipType.LOGS_TO_S3,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="GetModelInvocationLoggingConfiguration.s3Config.bucketName",
                    )
                )
            if resource.attributes.get("cloudwatch_log_group"):
                edges.append(
                    DependencyEdge(
                        edge_id=_edge_id(
                            resource.resource_id,
                            f"cloudwatch-log-group:{resource.attributes['cloudwatch_log_group']}",
                            RelationshipType.LOGS_TO_CLOUDWATCH,
                        ),
                        source_resource_id=resource.resource_id,
                        target_resource_id=(
                            f"cloudwatch-log-group:{resource.attributes['cloudwatch_log_group']}"
                        ),
                        relationship_type=RelationshipType.LOGS_TO_CLOUDWATCH,
                        confidence=RelationshipConfidence.CONFIRMED,
                        evidence="GetModelInvocationLoggingConfiguration.cloudWatchConfig.logGroupName",
                    )
                )

        # Inferred AgentCore coupling when tags share the same Application value is handled
        # via OWNED_BY_APPLICATION above. Direct runtime/gateway/memory links require API
        # fields that are still evolving; leave those for future confirmed edges.
        return edges, synthetics


def _application_tag(tags: dict[str, str]) -> str | None:
    for key in ("Application", "application", "app", "service", "Service"):
        if tags.get(key):
            return tags[key]
    return None


def _synthetic_model_ref(source: InventoryResource, model_ref: str) -> InventoryResource:
    return InventoryResource(
        resource_id=resource_id(
            ResourceKind.FOUNDATION_MODEL.value,
            source.account_id,
            source.region,
            model_ref,
        ),
        kind=ResourceKind.FOUNDATION_MODEL,
        arn=model_ref if model_ref.startswith("arn:") else None,
        name=model_ref,
        account_id=source.account_id,
        account_name=source.account_name,
        region=source.region,
        service="bedrock",
        attributes={"synthetic": True, "model_ref": model_ref},
    )


def _edge(
    *,
    source: InventoryResource,
    target: InventoryResource,
    relationship_type: RelationshipType,
    confidence: RelationshipConfidence,
    evidence: str,
) -> DependencyEdge:
    return DependencyEdge(
        edge_id=_edge_id(source.resource_id, target.resource_id, relationship_type),
        source_resource_id=source.resource_id,
        target_resource_id=target.resource_id,
        relationship_type=relationship_type,
        confidence=confidence,
        evidence=evidence,
    )


def _edge_id(source_id: str, target_id: str, relationship_type: RelationshipType) -> str:
    digest = hashlib.sha1(
        f"{source_id}|{target_id}|{relationship_type.value}".encode("utf-8")
    ).hexdigest()[:16]
    return f"edge:{digest}"
