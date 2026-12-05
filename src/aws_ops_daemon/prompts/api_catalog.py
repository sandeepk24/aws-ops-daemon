"""Validated read-only AWS APIs for Bedrock invocation-log analytics."""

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

# Ephemeral Logs Insights queries are required to read large log groups and do
# not mutate customer resources beyond temporary query execution.
_ALLOWED_EPHEMERAL_START_STOP = {
    ("logs", "StartQuery"),
    ("logs", "StopQuery"),
}


@dataclass(frozen=True)
class ApiOperation:
    service: str
    operation: str
    iam_action: str
    description: str


PROMPTS_API_OPERATIONS: tuple[ApiOperation, ...] = (
    ApiOperation("sts", "AssumeRole", "sts:AssumeRole", "Assume prompt analytics roles"),
    ApiOperation("sts", "GetCallerIdentity", "sts:GetCallerIdentity", "Validate caller identity"),
    ApiOperation("logs", "DescribeLogGroups", "logs:DescribeLogGroups", "Validate invocation log groups"),
    ApiOperation("logs", "FilterLogEvents", "logs:FilterLogEvents", "Read Bedrock invocation log events"),
    ApiOperation("logs", "StartQuery", "logs:StartQuery", "Optional Logs Insights query for large groups"),
    ApiOperation("logs", "GetQueryResults", "logs:GetQueryResults", "Read Logs Insights results"),
    ApiOperation("logs", "StopQuery", "logs:StopQuery", "Cancel ephemeral Logs Insights queries"),
    ApiOperation(
        "bedrock",
        "GetModelInvocationLoggingConfiguration",
        "bedrock:GetModelInvocationLoggingConfiguration",
        "Discover configured invocation-log destinations",
    ),
    ApiOperation("s3", "ListObjectsV2", "s3:ListBucket", "List approved invocation-log objects"),
    ApiOperation("s3", "GetObject", "s3:GetObject", "Read approved invocation-log objects"),
    ApiOperation("s3", "HeadObject", "s3:GetObject", "Inspect approved invocation-log objects"),
)


@lru_cache(maxsize=1)
def validate_prompts_api_catalog() -> tuple[ApiOperation, ...]:
    session = botocore.session.get_session()
    validated: list[ApiOperation] = []
    errors: list[str] = []
    for entry in PROMPTS_API_OPERATIONS:
        if entry.operation.startswith(_MUTATING_PREFIXES):
            if (entry.service, entry.operation) not in _ALLOWED_EPHEMERAL_START_STOP:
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
        raise ValueError("prompts API catalog validation failed: " + "; ".join(errors))
    return tuple(validated)


def assert_prompts_operation_allowed(service: str, operation: str) -> ApiOperation:
    for entry in validate_prompts_api_catalog():
        if entry.service == service and entry.operation == operation:
            return entry
    raise PermissionError(f"operation {service}.{operation} is not in the prompts allowlist")
