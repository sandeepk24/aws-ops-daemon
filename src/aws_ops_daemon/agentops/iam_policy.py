"""Generate least-privilege IAM policy for AgentOps reads."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aws_ops_daemon.agentops.api_catalog import validate_agentops_api_catalog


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
    return {
        "Version": "2012-10-17",
        "Statement": [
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
            {
                "Sid": "AwsOpsDaemonAgentOpsDenyMutations",
                "Effect": "Deny",
                "Action": [
                    "bedrock-agentcore:InvokeAgentRuntime",
                    "bedrock-agentcore:StopRuntimeSession",
                    "bedrock:InvokeModel",
                    "bedrock:InvokeModelWithResponseStream",
                    "bedrock:Converse",
                    "bedrock:ConverseStream",
                ],
                "Resource": "*",
            },
        ],
    }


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
