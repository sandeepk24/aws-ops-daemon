"""Per-region discovery orchestration with partial-failure handling."""

from __future__ import annotations

from datetime import UTC, datetime

from aws_ops_daemon.aws.session import SessionTarget
from aws_ops_daemon.inventory.clients import RefreshableTargetSession
from aws_ops_daemon.inventory.discoverers.agentcore import discover_agentcore
from aws_ops_daemon.inventory.discoverers.agents import discover_agents
from aws_ops_daemon.inventory.discoverers.bedrock_control import discover_bedrock_control_plane
from aws_ops_daemon.inventory.discoverers.common import probe_service
from aws_ops_daemon.inventory.discoverers.knowledge_bases import discover_knowledge_bases
from aws_ops_daemon.inventory.models import (
    InventoryError,
    InventoryResource,
    RegionalAvailability,
    TargetDiscoveryResult,
)
from aws_ops_daemon.schemas.common import MissingDataState


def discover_region_inventory(session_holder: RefreshableTargetSession) -> TargetDiscoveryResult:
    """Discover all supported inventory resources for one account/region target."""
    target = session_holder.target
    started = datetime.now(UTC)
    resources: list[InventoryResource] = []
    errors: list[InventoryError] = []
    availability: dict[str, RegionalAvailability] = {}

    # Identity probe also refreshes credentials early.
    try:
        sts = session_holder.client("sts")
        identity = sts.get_caller_identity()
        if identity.get("Account") and identity["Account"] != target.account.account_id:
            errors.append(
                InventoryError(
                    scope="sts",
                    operation="GetCallerIdentity",
                    error_type="AccountMismatch",
                    message=(
                        f"assumed role account {identity['Account']} does not match "
                        f"configured account {target.account.account_id}"
                    ),
                )
            )
        availability["sts"] = RegionalAvailability.AVAILABLE
    except Exception as exc:
        from aws_ops_daemon.inventory.clients import classify_regional_error

        regional, error = classify_regional_error(exc)
        availability["sts"] = regional
        errors.append(error.model_copy(update={"scope": "sts", "operation": "GetCallerIdentity"}))

    bedrock_availability, bedrock_resources, bedrock_errors = probe_service(
        session_holder,
        "bedrock",
        lambda client: discover_bedrock_control_plane(client, target),
    )
    availability["bedrock"] = bedrock_availability
    resources.extend(bedrock_resources)
    errors.extend(bedrock_errors)

    agent_availability, agent_resources, agent_errors = probe_service(
        session_holder,
        "bedrock-agent",
        lambda client: discover_agents(client, target),
    )
    availability["bedrock-agent"] = agent_availability
    resources.extend(agent_resources)
    errors.extend(agent_errors)

    # Knowledge bases reuse bedrock-agent when available; still attempt even if ListAgents failed.
    kb_availability, kb_resources, kb_errors = probe_service(
        session_holder,
        "bedrock-agent",
        lambda client: discover_knowledge_bases(client, target, session_holder),
    )
    # Do not overwrite a stronger earlier signal unless this call succeeded.
    if kb_availability == RegionalAvailability.AVAILABLE or "bedrock-agent" not in availability:
        availability["bedrock-agent"] = kb_availability
    resources.extend(kb_resources)
    errors.extend(kb_errors)

    agentcore_availability, agentcore_resources, agentcore_errors = probe_service(
        session_holder,
        "bedrock-agentcore-control",
        lambda client: discover_agentcore(client, target),
    )
    availability["bedrock-agentcore-control"] = agentcore_availability
    resources.extend(agentcore_resources)
    errors.extend(agentcore_errors)

    finished = datetime.now(UTC)
    state = _state_for_target(resources, errors, availability)
    return TargetDiscoveryResult(
        account_id=target.account.account_id,
        account_name=target.account.name,
        region=target.region,
        state=state,
        regional_availability=availability,
        resources=resources,
        errors=errors,
        started_at=started,
        finished_at=finished,
    )


def _state_for_target(
    resources: list[InventoryResource],
    errors: list[InventoryError],
    availability: dict[str, RegionalAvailability],
) -> MissingDataState:
    if resources and not errors:
        return MissingDataState.AVAILABLE
    if resources and errors:
        return MissingDataState.PARTIAL
    if not resources and any(
        value == RegionalAvailability.UNAVAILABLE for value in availability.values()
    ):
        return MissingDataState.MISSING
    if errors:
        return MissingDataState.ERROR
    return MissingDataState.MISSING
