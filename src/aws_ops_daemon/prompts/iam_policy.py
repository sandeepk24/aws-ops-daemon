"""Generate least-privilege IAM policy for invocation-log analytics."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aws_ops_daemon.security.iam_denies import READ_ONLY_DENY_STATEMENT

from aws_ops_daemon.config.models import PromptAnalyticsSettings
from aws_ops_daemon.prompts.api_catalog import validate_prompts_api_catalog


def generate_prompts_least_privilege_policy(
    *,
    role_arns: list[str] | None = None,
    settings: PromptAnalyticsSettings | None = None,
) -> dict[str, Any]:
    catalog = validate_prompts_api_catalog()
    actions = sorted(
        {
            entry.iam_action
            for entry in catalog
            if not (entry.service == "sts" and entry.operation == "AssumeRole")
            and entry.service != "s3"
        }
    )
    statements: list[dict[str, Any]] = [
        {
            "Sid": "AwsOpsDaemonPromptAnalyticsReads",
            "Effect": "Allow",
            "Action": actions,
            "Resource": "*",
        },
        {
            "Sid": "AwsOpsDaemonPromptAnalyticsAssumeRoles",
            "Effect": "Allow",
            "Action": ["sts:AssumeRole"],
            "Resource": role_arns or ["arn:aws:iam::*:role/aws-ops-daemon-readonly"],
        },
    ]

    # Scope S3 reads to approved destinations only when configured.
    destinations = list(settings.approved_s3_destinations) if settings else []
    if destinations:
        object_arns: list[str] = []
        bucket_arns: list[str] = []
        for dest in destinations:
            bucket_arns.append(f"arn:aws:s3:::{dest.bucket}")
            prefix = dest.key_prefix.lstrip("/")
            object_arns.append(f"arn:aws:s3:::{dest.bucket}/{prefix}*")
        statements.append(
            {
                "Sid": "AwsOpsDaemonPromptAnalyticsApprovedS3List",
                "Effect": "Allow",
                "Action": ["s3:ListBucket"],
                "Resource": sorted(set(bucket_arns)),
            }
        )
        statements.append(
            {
                "Sid": "AwsOpsDaemonPromptAnalyticsApprovedS3Get",
                "Effect": "Allow",
                "Action": ["s3:GetObject"],
                "Resource": sorted(set(object_arns)),
            }
        )
    else:
        statements.append(
            {
                "Sid": "AwsOpsDaemonPromptAnalyticsS3Placeholder",
                "Effect": "Allow",
                "Action": ["s3:ListBucket", "s3:GetObject"],
                "Resource": [
                    "arn:aws:s3:::REPLACE_WITH_APPROVED_INVOCATION_LOG_BUCKET",
                    "arn:aws:s3:::REPLACE_WITH_APPROVED_INVOCATION_LOG_BUCKET/*",
                ],
            }
        )

    statements.append(READ_ONLY_DENY_STATEMENT())
    return {"Version": "2012-10-17", "Statement": statements}


def write_prompts_least_privilege_policy(
    path: Path,
    *,
    role_arns: list[str] | None = None,
    settings: PromptAnalyticsSettings | None = None,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            generate_prompts_least_privilege_policy(role_arns=role_arns, settings=settings),
            indent=2,
        )
        + "\n"
    )
    return path
