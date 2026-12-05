"""Generate least-privilege IAM policy for AI storage optimization reads."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aws_ops_daemon.security.iam_denies import READ_ONLY_DENY_STATEMENT
from aws_ops_daemon.storage_opt.api_catalog import validate_storage_opt_api_catalog


def generate_storage_opt_least_privilege_policy(
    *,
    role_arns: list[str] | None = None,
) -> dict[str, Any]:
    """Build a read-only policy.

    ``s3:GetObject`` is included for S3 Inventory / Storage Lens report objects.
    Application code still refuses source-document downloads unless
    ``allow_download_source_documents`` is explicitly enabled.
    """
    catalog = validate_storage_opt_api_catalog()
    actions = sorted(
        {
            entry.iam_action
            for entry in catalog
            if not (entry.service == "sts" and entry.operation == "AssumeRole")
        }
    )

    statements: list[dict[str, Any]] = [
        {
            "Sid": "AwsOpsDaemonStorageOptReads",
            "Effect": "Allow",
            "Action": actions,
            "Resource": "*",
        },
        {
            "Sid": "AwsOpsDaemonStorageOptAssumeRoles",
            "Effect": "Allow",
            "Action": ["sts:AssumeRole"],
            "Resource": role_arns or ["arn:aws:iam::*:role/aws-ops-daemon-readonly"],
        },
        READ_ONLY_DENY_STATEMENT(sid="AwsOpsDaemonStorageOptDenyMutationsAndModelInvoke"),
        {
            "Sid": "AwsOpsDaemonStorageOptDenyStorageMutations",
            "Effect": "Deny",
            "Action": [
                "s3:PutLifecycleConfiguration",
                "s3:PutBucketVersioning",
                "s3:AbortMultipartUpload",
                "aoss:DeleteCollection",
                "aoss:UpdateCollection",
                "es:DeleteDomain",
                "es:UpdateDomainConfig",
                "rds:DeleteDBCluster",
                "rds:DeleteDBInstance",
                "rds:ModifyDBCluster",
                "rds:ModifyDBInstance",
            ],
            "Resource": "*",
        },
    ]
    return {"Version": "2012-10-17", "Statement": statements}


def write_storage_opt_least_privilege_policy(
    path: Path,
    *,
    role_arns: list[str] | None = None,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            generate_storage_opt_least_privilege_policy(role_arns=role_arns),
            indent=2,
        )
        + "\n"
    )
    return path
