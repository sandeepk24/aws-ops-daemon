"""Validated read-only AWS APIs used by Bedrock FinOps."""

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
    "StartCommitment",
    "StartSavings",
    "StartCostAllocation",
)


@dataclass(frozen=True)
class ApiOperation:
    service: str
    operation: str
    iam_action: str
    description: str


FINOPS_API_OPERATIONS: tuple[ApiOperation, ...] = (
    ApiOperation("sts", "AssumeRole", "sts:AssumeRole", "Assume FinOps roles"),
    ApiOperation("sts", "GetCallerIdentity", "sts:GetCallerIdentity", "Validate caller identity"),
    ApiOperation("ce", "GetCostAndUsage", "ce:GetCostAndUsage", "Collect Cost Explorer usage/cost"),
    ApiOperation("ce", "GetCostForecast", "ce:GetCostForecast", "Monthly cost forecasts"),
    ApiOperation("ce", "GetDimensionValues", "ce:GetDimensionValues", "Discover CE dimensions"),
    ApiOperation("ce", "GetTags", "ce:GetTags", "Discover cost allocation tags"),
    ApiOperation("pricing", "GetProducts", "pricing:GetProducts", "Verified Bedrock price list"),
    ApiOperation("pricing", "DescribeServices", "pricing:DescribeServices", "Discover pricing service codes"),
    ApiOperation("pricing", "GetAttributeValues", "pricing:GetAttributeValues", "Pricing attribute values"),
    ApiOperation("athena", "StartQueryExecution", "athena:StartQueryExecution", "Query CUR/CUR 2.0"),
    ApiOperation("athena", "GetQueryExecution", "athena:GetQueryExecution", "Poll CUR query status"),
    ApiOperation("athena", "GetQueryResults", "athena:GetQueryResults", "Read CUR query results"),
    ApiOperation("athena", "GetWorkGroup", "athena:GetWorkGroup", "Validate Athena workgroup"),
)


@lru_cache(maxsize=1)
def validate_finops_api_catalog() -> tuple[ApiOperation, ...]:
    session = botocore.session.get_session()
    validated: list[ApiOperation] = []
    errors: list[str] = []
    for entry in FINOPS_API_OPERATIONS:
        if entry.operation.startswith(_MUTATING_PREFIXES) and entry.operation != "StartQueryExecution":
            # Athena StartQueryExecution is required to read CUR and does not mutate AWS resources
            # beyond ephemeral query execution against a configured workgroup/output location.
            if entry.service != "athena":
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
        raise ValueError("finops API catalog validation failed: " + "; ".join(errors))
    return tuple(validated)


def assert_finops_operation_allowed(service: str, operation: str) -> ApiOperation:
    for entry in validate_finops_api_catalog():
        if entry.service == service and entry.operation == operation:
            return entry
    raise PermissionError(f"operation {service}.{operation} is not in the FinOps allowlist")
