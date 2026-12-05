"""Validate inventory dependency edges before delete/archive recommendations."""

from __future__ import annotations

from aws_ops_daemon.inventory.models import DependencyEdge, InventoryResource, RelationshipType
from aws_ops_daemon.storage_opt.models import AiS3Resource, DependencyCheck, VectorBackendProfile

_ACTIVE_RELATIONSHIPS = {
    RelationshipType.READS_FROM_S3,
    RelationshipType.LOGS_TO_S3,
    RelationshipType.HAS_DATA_SOURCE,
    RelationshipType.STORES_IN_VECTOR_STORE,
    RelationshipType.ATTACHED_KNOWLEDGE_BASE,
}


def validate_storage_dependencies(
    *,
    s3_resources: list[AiS3Resource],
    vector_backends: list[VectorBackendProfile],
    inventory_resources: list[InventoryResource],
    edges: list[DependencyEdge],
) -> dict[str, DependencyCheck]:
    """Return dependency checks keyed by bucket name or vector backend id."""
    resource_by_id = {resource.resource_id: resource for resource in inventory_resources}
    checks: dict[str, DependencyCheck] = {}

    for resource in s3_resources:
        key = resource.bucket_name
        related_edges = [
            edge
            for edge in edges
            if edge.relationship_type in _ACTIVE_RELATIONSHIPS
            and _edge_mentions_bucket(edge, resource, resource_by_id)
        ]
        kinds = sorted(
            {
                resource_by_id[edge.source_resource_id].kind.value
                for edge in related_edges
                if edge.source_resource_id in resource_by_id
            }
            | {
                resource_by_id[edge.target_resource_id].kind.value
                for edge in related_edges
                if edge.target_resource_id in resource_by_id
            }
        )
        linked = bool(resource.linked_knowledge_base_ids or resource.linked_application_ids or related_edges)
        checks[key] = DependencyCheck(
            resource_key=key,
            has_active_dependencies=linked if (related_edges or resource.linked_knowledge_base_ids) else None,
            dependency_count=len(related_edges) + len(resource.linked_knowledge_base_ids),
            dependency_kinds=kinds or (["knowledge_base"] if resource.linked_knowledge_base_ids else []),
            validated=True,
            notes=(
                ["active_ai_dependencies_present"]
                if linked
                else ["no_inventory_edges_observed; treat deletion proposals as blocked"]
            ),
        )

    for backend in vector_backends:
        related_edges = [
            edge
            for edge in edges
            if edge.relationship_type in _ACTIVE_RELATIONSHIPS
            and (
                edge.source_resource_id == backend.backend_id
                or edge.target_resource_id == backend.backend_id
            )
        ]
        linked = bool(backend.linked_knowledge_base_ids or related_edges)
        checks[backend.backend_id] = DependencyCheck(
            resource_key=backend.backend_id,
            has_active_dependencies=linked,
            dependency_count=len(related_edges) + len(backend.linked_knowledge_base_ids),
            dependency_kinds=["knowledge_base"] if backend.linked_knowledge_base_ids else [],
            validated=True,
            notes=(
                ["vector_backend_linked_to_knowledge_bases"]
                if linked
                else ["no_confirmed_kb_links; still require manual validation before delete"]
            ),
        )
    return checks


def _edge_mentions_bucket(
    edge: DependencyEdge,
    resource: AiS3Resource,
    resource_by_id: dict[str, InventoryResource],
) -> bool:
    for resource_id in (edge.source_resource_id, edge.target_resource_id):
        item = resource_by_id.get(resource_id)
        if item is None:
            continue
        if resource.inventory_resource_id and resource_id == resource.inventory_resource_id:
            return True
        if item.name == resource.bucket_name:
            return True
        if item.arn and resource.bucket_name in item.arn:
            return True
        attrs = item.attributes or {}
        if attrs.get("bucket_name") == resource.bucket_name:
            return True
        if attrs.get("s3_bucket_arn") and resource.bucket_name in str(attrs.get("s3_bucket_arn")):
            return True
    return False
