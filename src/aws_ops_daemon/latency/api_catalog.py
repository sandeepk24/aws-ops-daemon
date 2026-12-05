"""Validated read-only AWS APIs used by latency / CloudWatch performance analytics."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import botocore.session

_MUTATING_PREFIXES = (
    "Create",
    "Delete",
    "Update",
    "Put",
    "Tag",
    "Untag",
    "Start",
    "Stop",
    "Cancel",
)


@dataclass(frozen=True)
class ApiOperation:
    service: str
    operation: str
    iam_action: str
    description: str


LATENCY_API_OPERATIONS: tuple[ApiOperation, ...] = (
    ApiOperation("sts", "AssumeRole", "sts:AssumeRole", "Assume latency analysis roles"),
    ApiOperation("sts", "GetCallerIdentity", "sts:GetCallerIdentity", "Validate caller identity"),
    ApiOperation("cloudwatch", "ListMetrics", "cloudwatch:ListMetrics", "Discover metric names and dimensions"),
    ApiOperation(
        "cloudwatch",
        "GetMetricData",
        "cloudwatch:GetMetricData",
        "Collect metric timeseries and percentiles",
    ),
    ApiOperation(
        "cloudwatch",
        "GetMetricStatistics",
        "cloudwatch:GetMetricStatistics",
        "Fallback single-metric statistics when needed",
    ),
    # Optional X-Ray span evidence (disabled by default via config).
    ApiOperation(
        "xray",
        "GetTraceSummaries",
        "xray:GetTraceSummaries",
        "List traces for span latency classification",
    ),
    ApiOperation(
        "xray",
        "BatchGetTraces",
        "xray:BatchGetTraces",
        "Fetch trace documents for span breakdown",
    ),
)


@lru_cache(maxsize=1)
def validate_latency_api_catalog() -> tuple[ApiOperation, ...]:
    session = botocore.session.get_session()
    validated: list[ApiOperation] = []
    errors: list[str] = []
    for entry in LATENCY_API_OPERATIONS:
        if entry.operation.startswith(_MUTATING_PREFIXES):
            errors.append(f"{entry.service}.{entry.operation} looks mutating")
            continue
        try:
            model = session.get_service_model(entry.service)
        except Exception as exc:  # pragma: no cover
            errors.append(f"{entry.service}: {exc}")
            continue
        if entry.operation not in model.operation_names:
            errors.append(f"{entry.service}.{entry.operation} missing from botocore")
            continue
        validated.append(entry)
    if errors:
        raise ValueError("latency API catalog validation failed: " + "; ".join(errors))
    return tuple(validated)


def assert_latency_operation_allowed(service: str, operation: str) -> ApiOperation:
    for entry in validate_latency_api_catalog():
        if entry.service == service and entry.operation == operation:
            return entry
    raise PermissionError(f"operation {service}.{operation} is not in the latency allowlist")
