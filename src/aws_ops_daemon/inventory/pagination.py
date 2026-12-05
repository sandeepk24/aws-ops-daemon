"""Pagination helpers for boto3 clients used by inventory discoverers."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any


def iterate_pages(
    client: Any,
    operation_name: str,
    result_key: str,
    *,
    operation_kwargs: dict[str, Any] | None = None,
    page_size: int | None = 50,
) -> Iterator[dict[str, Any]]:
    """Yield items across all pages for a list-style boto3 operation.

    Prefers botocore paginators when available and falls back to manual
    nextToken iteration for services without a registered paginator.
    """
    kwargs = dict(operation_kwargs or {})
    if page_size is not None:
        if "maxResults" not in kwargs and _supports_param(client, operation_name, "maxResults"):
            kwargs["maxResults"] = page_size
        elif "MaxResults" not in kwargs and _supports_param(client, operation_name, "MaxResults"):
            kwargs["MaxResults"] = page_size

    if client.can_paginate(operation_name):
        paginator = client.get_paginator(operation_name)
        if page_size is not None:
            page_iterator = paginator.paginate(**kwargs, PaginationConfig={"PageSize": page_size})
        else:
            page_iterator = paginator.paginate(**kwargs)
        for page in page_iterator:
            for item in page.get(result_key, []) or []:
                yield item
        return

    token_key, next_token_key = _token_keys(client, operation_name)
    next_token: str | None = None
    while True:
        call_kwargs = dict(kwargs)
        if next_token:
            call_kwargs[token_key] = next_token
        response = getattr(client, _snake(operation_name))(**call_kwargs)
        for item in response.get(result_key, []) or []:
            yield item
        next_token = response.get(next_token_key)
        if not next_token:
            break


def _snake(operation_name: str) -> str:
    chars: list[str] = []
    for index, char in enumerate(operation_name):
        if char.isupper() and index > 0:
            chars.append("_")
        chars.append(char.lower())
    return "".join(chars)


def _supports_param(client: Any, operation_name: str, param_name: str) -> bool:
    model = client.meta.service_model.operation_model(operation_name)
    if model.input_shape is None:
        return False
    return param_name in model.input_shape.members


def _token_keys(client: Any, operation_name: str) -> tuple[str, str]:
    model = client.meta.service_model.operation_model(operation_name)
    input_members = set(model.input_shape.members) if model.input_shape else set()
    output_members = set(model.output_shape.members) if model.output_shape else set()
    if "nextToken" in input_members and "nextToken" in output_members:
        return "nextToken", "nextToken"
    if "NextToken" in input_members and "NextToken" in output_members:
        return "NextToken", "NextToken"
    return "nextToken", "nextToken"


def map_optional(value: Any, mapper: Callable[[Any], Any]) -> Any | None:
    """Map a value when present."""
    if value is None:
        return None
    return mapper(value)
