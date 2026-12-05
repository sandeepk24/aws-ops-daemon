"""AWS resource discovery and inventory package."""

from aws_ops_daemon.inventory.graph import DependencyGraphBuilder
from aws_ops_daemon.inventory.iam_policy import generate_least_privilege_policy
from aws_ops_daemon.inventory.models import (
    DependencyEdge,
    InventoryResource,
    InventorySnapshot,
    RelationshipConfidence,
    ResourceKind,
)
from aws_ops_daemon.inventory.orchestrator import InventoryDiscoveryService

__all__ = [
    "DependencyEdge",
    "DependencyGraphBuilder",
    "InventoryDiscoveryService",
    "InventoryResource",
    "InventorySnapshot",
    "RelationshipConfidence",
    "ResourceKind",
    "generate_least_privilege_policy",
]
