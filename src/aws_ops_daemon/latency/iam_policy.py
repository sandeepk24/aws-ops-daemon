"""Generate least-privilege IAM policy for latency / CloudWatch reads."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aws_ops_daemon.security.iam_denies import READ_ONLY_DENY_STATEMENT

from aws_ops_daemon.latency.api_catalog import validate_latency_api_catalog


def generate_latency_least_privilege_policy(*, role_arns: list[str] | None = None) -> dict[str, Any]:
    catalog = validate_latency_api_catalog()
    actions = sorted(
        {
            entry.iam_action
            for entry in catalog
            if not (entry.service == "sts" and entry.operation == "AssumeRole")
        }
    )
    statements: list[dict[str, Any]] = [
        {
            "Sid": "AwsOpsDaemonLatencyReads",
            "Effect": "Allow",
            "Action": actions,
            "Resource": "*",
        },
        {
            "Sid": "AwsOpsDaemonLatencyAssumeRoles",
            "Effect": "Allow",
            "Action": ["sts:AssumeRole"],
            "Resource": role_arns or ["arn:aws:iam::*:role/aws-ops-daemon-readonly"],
        },
    ]
    statements.append(READ_ONLY_DENY_STATEMENT())
    return {"Version": "2012-10-17", "Statement": statements}


def write_latency_least_privilege_policy(path: Path, *, role_arns: list[str] | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(generate_latency_least_privilege_policy(role_arns=role_arns), indent=2) + "\n"
    )
    return path
