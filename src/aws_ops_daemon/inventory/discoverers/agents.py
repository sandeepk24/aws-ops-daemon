"""Discover Bedrock Agents, aliases, versions, and attached knowledge bases."""

from __future__ import annotations

from typing import Any

from aws_ops_daemon.aws.session import SessionTarget
from aws_ops_daemon.inventory.clients import ReadOnlyClientProxy
from aws_ops_daemon.inventory.discoverers.common import (
    collect_pages,
    resource_id,
    safe_list_tags,
)
from aws_ops_daemon.inventory.models import InventoryResource, ResourceKind


def discover_agents(client: ReadOnlyClientProxy, target: SessionTarget) -> list[InventoryResource]:
    resources: list[InventoryResource] = []
    for summary in collect_pages(client, "ListAgents", "agentSummaries"):
        agent_id = summary.get("agentId")
        if not agent_id:
            continue
        agent_details: dict[str, Any] = {}
        try:
            agent_details = (client.get_agent(agentId=agent_id) or {}).get("agent") or {}
        except Exception:
            agent_details = {}
        agent_arn = agent_details.get("agentArn") or summary.get("agentArn")
        tags = safe_list_tags(client, agent_arn)
        foundation_model = agent_details.get("foundationModel") or summary.get("foundationModel")
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.BEDROCK_AGENT.value,
                    target.account.account_id,
                    target.region,
                    str(agent_id),
                ),
                kind=ResourceKind.BEDROCK_AGENT,
                arn=agent_arn,
                name=agent_details.get("agentName") or summary.get("agentName"),
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="bedrock-agent",
                status=agent_details.get("agentStatus") or summary.get("agentStatus"),
                tags=tags,
                attributes={
                    "agent_id": agent_id,
                    "foundation_model": foundation_model,
                    "agent_resource_role_arn": agent_details.get("agentResourceRoleArn"),
                    "guardrail_configuration": agent_details.get("guardrailConfiguration"),
                    "latest_version_hint": agent_details.get("agentVersion") or "DRAFT",
                },
            )
        )

        for alias in collect_pages(
            client,
            "ListAgentAliases",
            "agentAliasSummaries",
            operation_kwargs={"agentId": agent_id},
        ):
            alias_id = alias.get("agentAliasId")
            if not alias_id:
                continue
            alias_arn = alias.get("agentAliasArn")
            resources.append(
                InventoryResource(
                    resource_id=resource_id(
                        ResourceKind.BEDROCK_AGENT_ALIAS.value,
                        target.account.account_id,
                        target.region,
                        f"{agent_id}:{alias_id}",
                    ),
                    kind=ResourceKind.BEDROCK_AGENT_ALIAS,
                    arn=alias_arn,
                    name=alias.get("agentAliasName"),
                    account_id=target.account.account_id,
                    account_name=target.account.name,
                    region=target.region,
                    service="bedrock-agent",
                    status=alias.get("agentAliasStatus") or alias.get("status"),
                    tags=safe_list_tags(client, alias_arn),
                    attributes={
                        "agent_id": agent_id,
                        "agent_alias_id": alias_id,
                        "routing_configuration": alias.get("routingConfiguration") or [],
                    },
                )
            )

        for version in collect_pages(
            client,
            "ListAgentVersions",
            "agentVersionSummaries",
            operation_kwargs={"agentId": agent_id},
        ):
            version_id = version.get("agentVersion")
            if not version_id:
                continue
            resources.append(
                InventoryResource(
                    resource_id=resource_id(
                        ResourceKind.BEDROCK_AGENT_VERSION.value,
                        target.account.account_id,
                        target.region,
                        f"{agent_id}:{version_id}",
                    ),
                    kind=ResourceKind.BEDROCK_AGENT_VERSION,
                    arn=None,
                    name=f"{summary.get('agentName') or agent_id}:{version_id}",
                    account_id=target.account.account_id,
                    account_name=target.account.name,
                    region=target.region,
                    service="bedrock-agent",
                    status=version.get("agentStatus"),
                    attributes={
                        "agent_id": agent_id,
                        "agent_version": version_id,
                        "foundation_model": foundation_model,
                    },
                )
            )
            # Confirmed KB attachments are discovered via ListAgentKnowledgeBases.
            try:
                attached = collect_pages(
                    client,
                    "ListAgentKnowledgeBases",
                    "agentKnowledgeBaseSummaries",
                    operation_kwargs={"agentId": agent_id, "agentVersion": str(version_id)},
                )
            except Exception:
                attached = []
            # Stash attachments on the version attributes for the graph builder.
            resources[-1].attributes["attached_knowledge_bases"] = [
                {
                    "knowledge_base_id": item.get("knowledgeBaseId"),
                    "description": item.get("description"),
                    "knowledge_base_state": item.get("knowledgeBaseState"),
                }
                for item in attached
                if item.get("knowledgeBaseId")
            ]
    return resources
