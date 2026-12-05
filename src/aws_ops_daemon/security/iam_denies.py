"""Explicit Deny statements enforcing read-only / no-LLM defaults across lenses."""

from __future__ import annotations

from typing import Any

# Broad mutation + model invocation denies layered on top of least-privilege Allows.
# Explicit Deny wins over Allow for defense-in-depth on shared/cross-account roles.
READ_ONLY_DENY_ACTIONS: tuple[str, ...] = (
    "bedrock:InvokeModel",
    "bedrock:InvokeModelWithResponseStream",
    "bedrock:Converse",
    "bedrock:ConverseStream",
    "bedrock:RetrieveAndGenerate",
    "bedrock:RetrieveAndGenerateStream",
    "bedrock:ApplyGuardrail",
    "bedrock-agent:InvokeAgent",
    "bedrock-agent:StartIngestionJob",
    "bedrock-agent-runtime:InvokeAgent",
    "bedrock-agent-runtime:RetrieveAndGenerate",
    "bedrock-agentcore:InvokeAgentRuntime",
    "s3:DeleteObject",
    "s3:DeleteObjectVersion",
    "s3:PutObject",
    "s3:PutBucketPolicy",
    "athena:CreateNamedQuery",
    "athena:DeleteNamedQuery",
    "ce:CreateAnomalyMonitor",
    "ce:CreateAnomalySubscription",
)


def READ_ONLY_DENY_STATEMENT(*, sid: str = "AwsOpsDaemonDenyMutationsAndModelInvoke") -> dict[str, Any]:
    return {
        "Sid": sid,
        "Effect": "Deny",
        "Action": list(READ_ONLY_DENY_ACTIONS),
        "Resource": "*",
    }
