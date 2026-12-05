"""Generate least-privilege IAM policy for AgentOps reads."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aws_ops_daemon.agentops.api_catalog import validate_agentops_api_catalog
from aws_ops_daemon.security.iam_denies import READ_ONLY_DENY_STATEMENT


def generate_agentops_least_privilege_policy(
    *,
    role_arns: list[str] | None = None,
) -> dict[str, Any]:
    catalog = validate_agentops_api_catalog()
    actions = sorted(
        {
            entry.iam_action
            for entry in catalog
            if not (entry.service == "sts" and entry.operation == "AssumeRole")
        }
    )
    statements: list[dict[str, Any]] = [
        {
            "Sid": "AwsOpsDaemonAgentOpsReads",
            "Effect": "Allow",
            "Action": actions,
            "Resource": "*",
        },
        {
            "Sid": "AwsOpsDaemonAgentOpsAssumeRoles",
            "Effect": "Allow",
            "Action": ["sts:AssumeRole"],
            "Resource": role_arns or ["arn:aws:iam::*:role/aws-ops-daemon-readonly"],
        },
        READ_ONLY_DENY_STATEMENT(sid="AwsOpsDaemonAgentOpsDenyMutations"),
    ]
    return {"Version": "2012-10-17", "Statement": statements}


def write_agentops_least_privilege_policy(
    path: Path,
    *,
    role_arns: list[str] | None = None,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(generate_agentops_least_privilege_policy(role_arns=role_arns), indent=2) + "\n"
    )
    return path
