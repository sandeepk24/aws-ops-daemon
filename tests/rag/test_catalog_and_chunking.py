from pathlib import Path

import pytest

from aws_ops_daemon.rag.api_catalog import (
    assert_rag_operation_allowed,
    assert_retrieve_authorized,
    validate_rag_api_catalog,
)
from aws_ops_daemon.rag.chunking import parse_chunking_strategy
from aws_ops_daemon.rag.iam_policy import generate_rag_least_privilege_policy
from aws_ops_daemon.rag.models import ChunkingStrategy


def test_rag_api_catalog_excludes_retrieve_and_generate() -> None:
    catalog = validate_rag_api_catalog()
    ops = {(entry.service, entry.operation) for entry in catalog}
    assert ("bedrock-agent", "ListKnowledgeBases") in ops
    assert ("bedrock-agent", "ListIngestionJobs") in ops
    assert ("bedrock-agent-runtime", "Retrieve") in ops
    assert ("bedrock-agent-runtime", "RetrieveAndGenerate") not in ops
    assert_rag_operation_allowed("bedrock-agent", "GetDataSource")


def test_retrieve_requires_explicit_authorization() -> None:
    with pytest.raises(PermissionError):
        assert_retrieve_authorized(allow_retrieve=False)
    assert_retrieve_authorized(allow_retrieve=True)


def test_rag_policy_denies_ingest_and_generate() -> None:
    policy = generate_rag_least_privilege_policy(include_retrieve=False)
    deny_actions = {
        action
        for stmt in policy["Statement"]
        if stmt.get("Effect") == "Deny"
        for action in stmt.get("Action", [])
    }
    assert "bedrock:StartIngestionJob" in deny_actions or "bedrock-agent:StartIngestionJob" in deny_actions
    assert "bedrock:RetrieveAndGenerate" in deny_actions
    actions = next(s for s in policy["Statement"] if s["Sid"] == "AwsOpsDaemonRagReads")["Action"]
    assert "bedrock:Retrieve" not in actions


def test_parse_fixed_chunking() -> None:
    strategy, max_tokens, overlap, levels, parsing = parse_chunking_strategy(
        {
            "parsingConfiguration": {"parsingStrategy": "BEDROCK_FOUNDATION_MODEL"},
            "chunkingConfiguration": {
                "chunkingStrategy": "FIXED_SIZE",
                "fixedSizeChunkingConfiguration": {"maxTokens": 300, "overlapPercentage": 10},
            },
        }
    )
    assert strategy == ChunkingStrategy.FIXED_SIZE
    assert max_tokens == 300
    assert overlap == 10
    assert levels == []
    assert parsing == "BEDROCK_FOUNDATION_MODEL"


def test_committed_rag_policy_exists() -> None:
    path = Path("policies/aws-ops-daemon-rag-readonly.json")
    assert path.exists()
    text = path.read_text()
    assert "StartIngestionJob" in text
    assert "RetrieveAndGenerate" in text
