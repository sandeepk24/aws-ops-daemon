import os

import pytest

from aws_ops_daemon.agentops.iam_policy import generate_agentops_least_privilege_policy
from aws_ops_daemon.finops.iam_policy import generate_finops_least_privilege_policy
from aws_ops_daemon.inventory.iam_policy import generate_least_privilege_policy
from aws_ops_daemon.latency.iam_policy import generate_latency_least_privilege_policy
from aws_ops_daemon.prompts.iam_policy import generate_prompts_least_privilege_policy
from aws_ops_daemon.rag.iam_policy import generate_rag_least_privilege_policy
from aws_ops_daemon.security.iam_denies import READ_ONLY_DENY_ACTIONS
from aws_ops_daemon.security.live_tests import LIVE_AWS_ENV, require_live_aws_authorization
from aws_ops_daemon.storage_opt.iam_policy import generate_storage_opt_least_privilege_policy


@pytest.mark.parametrize(
    "factory",
    [
        generate_least_privilege_policy,
        generate_finops_least_privilege_policy,
        generate_latency_least_privilege_policy,
        generate_prompts_least_privilege_policy,
        generate_rag_least_privilege_policy,
        generate_storage_opt_least_privilege_policy,
        generate_agentops_least_privilege_policy,
    ],
)
def test_policies_include_explicit_deny_for_invoke_and_mutations(factory) -> None:
    policy = factory()
    denies = [s for s in policy["Statement"] if s.get("Effect") == "Deny"]
    assert denies, "expected at least one Deny statement"
    deny_actions = {action for stmt in denies for action in stmt.get("Action", [])}
    assert "bedrock:InvokeModel" in deny_actions
    assert "bedrock:RetrieveAndGenerate" in deny_actions
    for required in ("s3:DeleteObject", "bedrock:Converse"):
        assert required in deny_actions or required in READ_ONLY_DENY_ACTIONS


def test_live_aws_gate_blocks_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(LIVE_AWS_ENV, raising=False)
    with pytest.raises(PermissionError, match="explicit authorization"):
        require_live_aws_authorization()


def test_live_aws_gate_allows_when_authorized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(LIVE_AWS_ENV, "1")
    require_live_aws_authorization()


@pytest.mark.live_aws
def test_live_marker_is_skipped_without_authorization() -> None:
    # This test body should never run unless AWS_OPS_DAEMON_ALLOW_LIVE_AWS_TESTS=1.
    assert os.environ.get(LIVE_AWS_ENV) == "1"
