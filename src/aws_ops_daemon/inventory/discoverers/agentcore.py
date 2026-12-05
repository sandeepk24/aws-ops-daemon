"""Discover Bedrock AgentCore runtimes, gateways, and memory resources."""

from __future__ import annotations

from aws_ops_daemon.aws.session import SessionTarget
from aws_ops_daemon.inventory.clients import ReadOnlyClientProxy
from aws_ops_daemon.inventory.discoverers.common import (
    collect_pages,
    resource_id,
    safe_list_tags,
)
from aws_ops_daemon.inventory.models import InventoryResource, ResourceKind


def discover_agentcore(
    client: ReadOnlyClientProxy,
    target: SessionTarget,
) -> list[InventoryResource]:
    resources: list[InventoryResource] = []
    resources.extend(_runtimes(client, target))
    resources.extend(_gateways(client, target))
    resources.extend(_memories(client, target))
    return resources


def _runtimes(client: ReadOnlyClientProxy, target: SessionTarget) -> list[InventoryResource]:
    resources: list[InventoryResource] = []
    for item in collect_pages(client, "ListAgentRuntimes", "agentRuntimes"):
        runtime_id = (
            item.get("agentRuntimeId")
            or item.get("agentRuntimeArn")
            or item.get("name")
        )
        if not runtime_id:
            continue
        arn = item.get("agentRuntimeArn")
        details = dict(item)
        try:
            if item.get("agentRuntimeId"):
                details = client.get_agent_runtime(agentRuntimeId=item["agentRuntimeId"]) or item
                # Some control-plane Get* responses nest the object.
                if "agentRuntime" in details:
                    details = details["agentRuntime"]
                arn = details.get("agentRuntimeArn") or arn
        except Exception:
            details = dict(item)
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.AGENTCORE_RUNTIME.value,
                    target.account.account_id,
                    target.region,
                    str(runtime_id),
                ),
                kind=ResourceKind.AGENTCORE_RUNTIME,
                arn=arn,
                name=details.get("agentRuntimeName") or details.get("name") or item.get("name"),
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="bedrock-agentcore-control",
                status=details.get("status") or item.get("status"),
                tags=safe_list_tags(client, arn),
                attributes={
                    "agent_runtime_id": details.get("agentRuntimeId") or item.get("agentRuntimeId"),
                    "raw_summary_keys": sorted(item.keys()),
                },
            )
        )
    return resources


def _gateways(client: ReadOnlyClientProxy, target: SessionTarget) -> list[InventoryResource]:
    resources: list[InventoryResource] = []
    for item in collect_pages(client, "ListGateways", "items"):
        gateway_id = item.get("gatewayId") or item.get("gatewayArn") or item.get("name")
        if not gateway_id:
            continue
        arn = item.get("gatewayArn")
        details = dict(item)
        try:
            if item.get("gatewayIdentifier") or item.get("gatewayId"):
                identifier = item.get("gatewayIdentifier") or item.get("gatewayId")
                details = client.get_gateway(gatewayIdentifier=identifier) or item
                if "gateway" in details:
                    details = details["gateway"]
                arn = details.get("gatewayArn") or arn
        except TypeError:
            try:
                details = client.get_gateway(gatewayId=str(gateway_id)) or item
                if "gateway" in details:
                    details = details["gateway"]
                arn = details.get("gatewayArn") or arn
            except Exception:
                details = dict(item)
        except Exception:
            details = dict(item)
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.AGENTCORE_GATEWAY.value,
                    target.account.account_id,
                    target.region,
                    str(gateway_id),
                ),
                kind=ResourceKind.AGENTCORE_GATEWAY,
                arn=arn,
                name=details.get("name") or item.get("name"),
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="bedrock-agentcore-control",
                status=details.get("status") or item.get("status"),
                tags=safe_list_tags(client, arn),
                attributes={"gateway_id": details.get("gatewayId") or item.get("gatewayId")},
            )
        )
    return resources


def _memories(client: ReadOnlyClientProxy, target: SessionTarget) -> list[InventoryResource]:
    resources: list[InventoryResource] = []
    for item in collect_pages(client, "ListMemories", "memories"):
        memory_id = item.get("id") or item.get("memoryId") or item.get("arn")
        if not memory_id:
            continue
        arn = item.get("arn") or item.get("memoryArn")
        details = dict(item)
        try:
            details = client.get_memory(memoryId=str(memory_id)) or item
            if "memory" in details:
                details = details["memory"]
            arn = details.get("arn") or details.get("memoryArn") or arn
        except Exception:
            details = dict(item)
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.AGENTCORE_MEMORY.value,
                    target.account.account_id,
                    target.region,
                    str(memory_id),
                ),
                kind=ResourceKind.AGENTCORE_MEMORY,
                arn=arn,
                name=details.get("name") or item.get("name"),
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="bedrock-agentcore-control",
                status=details.get("status") or item.get("status"),
                tags=safe_list_tags(client, arn),
                attributes={"memory_id": memory_id},
            )
        )
    return resources
