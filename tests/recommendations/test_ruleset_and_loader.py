from pathlib import Path

import pytest

from aws_ops_daemon.config.models import RecommendationEngineSettings
from aws_ops_daemon.recommendations.engine.loader import default_ruleset_path, load_ruleset


EXPECTED_RULE_IDS = {
    "excessive_prompt_tokens",
    "oversized_outputs",
    "repeated_prompt_prefixes",
    "low_cache_utilization",
    "expensive_model_selection",
    "excessive_agent_iterations",
    "repeated_tool_calls",
    "rag_context_inflation",
    "unnecessary_retries",
    "ingestion_churn",
    "oversized_vector_databases",
    "storage_inefficiencies",
}


def test_default_ruleset_loads_twelve_rules() -> None:
    ruleset = load_ruleset()
    assert ruleset.ruleset_id == "aws-ops-daemon-default"
    assert ruleset.version == "1.0.0"
    assert {rule.id for rule in ruleset.rules} == EXPECTED_RULE_IDS
    assert default_ruleset_path().exists()


def test_each_rule_has_required_finding_fields() -> None:
    ruleset = load_ruleset()
    for rule in ruleset.rules:
        assert rule.root_cause_hypothesis
        assert rule.remediation_steps
        assert rule.validation_plan
        assert rule.rollback_plan
        assert rule.latency_impact
        assert rule.code_or_config_changes
        assert rule.savings.savings_fraction_low <= rule.savings.savings_fraction_high
        assert rule.savings_groups


def test_settings_forbid_auto_apply_and_guaranteed_claims() -> None:
    with pytest.raises(ValueError, match="auto_apply_remediations"):
        RecommendationEngineSettings(auto_apply_remediations=True)
    with pytest.raises(ValueError, match="claim_guaranteed_savings"):
        RecommendationEngineSettings(claim_guaranteed_savings=True)


def test_missing_ruleset_path_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_ruleset(tmp_path / "missing.yaml")
