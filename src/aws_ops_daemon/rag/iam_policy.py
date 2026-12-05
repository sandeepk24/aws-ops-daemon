"""Generate least-privilege IAM policy for RAG analytics reads."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aws_ops_daemon.rag.api_catalog import validate_rag_api_catalog
from aws_ops_daemon.security.iam_denies import READ_ONLY_DENY_STATEMENT


def generate_rag_least_privilege_policy(
    *,
    role_arns: list[str] | None = None,
    include_retrieve: bool = False,
) -> dict[str, Any]:
    catalog = validate_rag_api_catalog()
    actions = sorted(
        {
            entry.iam_action
            for entry in catalog
            if not (entry.service == "sts" and entry.operation == "AssumeRole")
            and not (entry.service == "bedrock-agent-runtime" and not include_retrieve)
        }
    )
    statements: list[dict[str, Any]] = [
        {
            "Sid": "AwsOpsDaemonRagReads",
            "Effect": "Allow",
            "Action": actions,
            "Resource": "*",
        },
        {
            "Sid": "AwsOpsDaemonRagAssumeRoles",
            "Effect": "Allow",
            "Action": ["sts:AssumeRole"],
            "Resource": role_arns or ["arn:aws:iam::*:role/aws-ops-daemon-readonly"],
        },
    ]
    statements.append(READ_ONLY_DENY_STATEMENT(sid="AwsOpsDaemonRagDenyMutationsAndModelInvoke"))
    if not include_retrieve:
        statements.append(
            {
                "Sid": "AwsOpsDaemonRagDenyIngestAndGenerate",
                "Effect": "Deny",
                "Action": [
                    "bedrock:StartIngestionJob",
                    "bedrock:IngestKnowledgeBaseDocuments",
                    "bedrock-agent:StartIngestionJob",
                ],
                "Resource": "*",
            }
        )
    return {"Version": "2012-10-17", "Statement": statements}


def write_rag_least_privilege_policy(
    path: Path,
    *,
    role_arns: list[str] | None = None,
    include_retrieve: bool = False,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            generate_rag_least_privilege_policy(
                role_arns=role_arns, include_retrieve=include_retrieve
            ),
            indent=2,
        )
        + "\n"
    )
    return path
