"""Generate a least-privilege IAM policy for inventory discovery."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aws_ops_daemon.security.iam_denies import READ_ONLY_DENY_STATEMENT

from aws_ops_daemon.inventory.api_catalog import validate_inventory_api_catalog


def generate_least_privilege_policy(
    *,
    role_arns: list[str] | None = None,
    include_sts_assumerole: bool = True,
) -> dict[str, Any]:
    """Build an IAM policy document covering validated inventory read APIs only."""
    catalog = validate_inventory_api_catalog()
    actions = sorted({entry.iam_action for entry in catalog if entry.service != "sts" or entry.operation != "AssumeRole"})

    statements: list[dict[str, Any]] = [
        {
            "Sid": "AwsOpsDaemonInventoryReads",
            "Effect": "Allow",
            "Action": actions,
            "Resource": "*",
        }
    ]

    if include_sts_assumerole:
        resources = role_arns or ["arn:aws:iam::*:role/aws-ops-daemon-readonly"]
        statements.append(
            {
                "Sid": "AwsOpsDaemonAssumeConfiguredRoles",
                "Effect": "Allow",
                "Action": ["sts:AssumeRole"],
                "Resource": resources,
            }
        )

    statements.append(READ_ONLY_DENY_STATEMENT())
    return {
        "Version": "2012-10-17",
        "Statement": statements,
    }


def write_least_privilege_policy(path: Path, *, role_arns: list[str] | None = None) -> Path:
    """Write the generated policy JSON to disk."""
    policy = generate_least_privilege_policy(role_arns=role_arns)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(policy, indent=2) + "\n", encoding="utf-8")
    return path
