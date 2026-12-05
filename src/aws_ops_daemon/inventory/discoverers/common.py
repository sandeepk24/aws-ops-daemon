"""Shared helpers for inventory discoverers."""

from __future__ import annotations

from typing import Any

from aws_ops_daemon.inventory.clients import ReadOnlyClientProxy, classify_regional_error
from aws_ops_daemon.inventory.models import InventoryError, InventoryResource, RegionalAvailability
from aws_ops_daemon.inventory.pagination import iterate_pages


def resource_id(kind: str, account_id: str, region: str, identifier: str) -> str:
    return f"{kind}:{account_id}:{region}:{identifier}"


def tags_from_list(tag_list: list[dict[str, Any]] | None) -> dict[str, str]:
    tags: dict[str, str] = {}
    for item in tag_list or []:
        key = item.get("key") or item.get("Key")
        value = item.get("value") or item.get("Value")
        if key is not None and value is not None:
            tags[str(key)] = str(value)
    return tags


def safe_list_tags(client: ReadOnlyClientProxy, resource_arn: str | None) -> dict[str, str]:
    if not resource_arn:
        return {}
    try:
        operation = client.meta.service_model.operation_model("ListTagsForResource")
        members = set(operation.input_shape.members) if operation.input_shape else set()
        kwargs: dict[str, str]
        if "resourceARN" in members:
            kwargs = {"resourceARN": resource_arn}
        elif "resourceArn" in members:
            kwargs = {"resourceArn": resource_arn}
        else:
            return {}
        response = client.list_tags_for_resource(**kwargs)
        return tags_from_list(response.get("tags") or response.get("Tags"))
    except Exception:
        # Tag reads are best-effort; missing tag permissions must not fail inventory.
        return {}


def collect_pages(
    client: ReadOnlyClientProxy,
    operation_name: str,
    result_key: str,
    *,
    operation_kwargs: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    return list(
        iterate_pages(
            client,
            operation_name,
            result_key,
            operation_kwargs=operation_kwargs,
        )
    )


def probe_service(
    session_holder: Any,
    service_name: str,
    probe,
) -> tuple[RegionalAvailability, list[InventoryResource], list[InventoryError]]:
    """Run a discoverer probe and translate failures into partial-error state."""
    try:
        client = session_holder.client(service_name)
        resources = probe(client)
        return RegionalAvailability.AVAILABLE, resources, []
    except Exception as exc:
        availability, error = classify_regional_error(exc)
        error = error.model_copy(update={"scope": service_name})
        return availability, [], [error]
