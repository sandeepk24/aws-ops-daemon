import pytest

from aws_ops_daemon.recommendations.engine.allocator import allocate_savings
from aws_ops_daemon.recommendations.engine.context import build_context
from aws_ops_daemon.recommendations.engine.evaluator import evaluate_ruleset
from aws_ops_daemon.recommendations.engine.loader import load_ruleset
from aws_ops_daemon.recommendations.engine.models import WhatIfScenarioKind, WhatIfScenarioRequest
from aws_ops_daemon.recommendations.engine.ranking import rank_findings
from aws_ops_daemon.recommendations.engine.service import RecommendationEngineService
from aws_ops_daemon.recommendations.engine.simulator import simulate_scenario


def _rich_metrics() -> dict[str, float]:
    return {
        "avg_input_tokens": 12000.0,
        "p95_input_tokens": 20000.0,
        "estimated_input_token_spend_usd": 1000.0,
        "expensive_prompt_findings": 3.0,
        "avg_output_tokens": 3000.0,
        "p95_output_tokens": 5000.0,
        "estimated_output_token_spend_usd": 400.0,
        "context_bloat_findings": 2.0,
        "duplicate_findings": 5.0,
        "repeated_prefix_share": 0.4,
        "cache_eligible_input_tokens": 8000.0,
        "cache_hit_rate": 0.05,
        "cache_read_tokens": 100.0,
        "cache_write_tokens": 50.0,
        "premium_model_spend_share": 0.7,
        "estimated_model_spend_usd": 2000.0,
        "model_invocation_count": 1000.0,
        "avg_model_invocations_per_execution": 12.0,
        "estimated_agent_spend_usd": 800.0,
        "loop_cycle_findings": 4.0,
        "repeated_tool_call_findings": 6.0,
        "avg_retrieved_context_tokens": 6000.0,
        "estimated_rag_context_spend_usd": 500.0,
        "retrieval_stat_rows": 10.0,
        "retry_amplification_findings": 3.0,
        "estimated_retry_spend_usd": 150.0,
        "total_documents_modified": 500.0,
        "estimated_ingestion_spend_usd": 300.0,
        "ingestion_jobs": 20.0,
        "embedding_cost_rows": 5.0,
        "vector_storage_gb": 250.0,
        "estimated_vector_storage_spend_usd": 600.0,
        "vector_backends": 2.0,
        "reclaimable_storage_gb": 120.0,
        "estimated_reclaimable_storage_spend_usd": 220.0,
        "duplicate_candidate_bytes": 1.0e11,
    }


def test_evaluate_emits_rich_findings() -> None:
    ruleset = load_ruleset()
    context = build_context(
        metrics=_rich_metrics(),
        labels={
            "top_prompt_template": "tmpl-a",
            "top_model_id": "anthropic.claude",
            "top_agent_id": "agent-1",
            "top_knowledge_base_id": "kb-1",
            "top_vector_backend_id": "os-1",
            "top_s3_prefix": "s3://bucket/ai/",
        },
        account_id="111122223333",
        environment="prod",
        measurement_period="2026-11",
    )
    findings = evaluate_ruleset(ruleset, context)
    assert len(findings) == 12
    sample = findings[0]
    assert sample.finding_id
    assert sample.severity
    assert sample.account_id == "111122223333"
    assert sample.environment == "prod"
    assert sample.measurement_period == "2026-11"
    assert sample.root_cause_hypothesis
    assert sample.current_estimated_cost_usd is not None
    assert sample.projected_savings_usd_low is not None
    assert sample.projected_savings_usd_high is not None
    assert sample.projected_savings_usd_low <= sample.projected_savings_usd_high
    assert sample.savings_guaranteed is False
    assert sample.confidence
    assert sample.implementation_effort
    assert sample.remediation_steps
    assert sample.validation_plan
    assert sample.rollback_plan
    assert "never" in " ".join(sample.notes).lower() or "Projected" in sample.notes[0]


def test_allocator_prevents_double_counting() -> None:
    ruleset = load_ruleset()
    context = build_context(metrics=_rich_metrics(), account_id="111122223333")
    findings = evaluate_ruleset(ruleset, context)
    allocated, raw_total, allocated_total = allocate_savings(
        findings, ruleset, prevent_double_counting=True
    )
    assert raw_total > allocated_total
    assert all(f.allocated_savings_usd is not None for f in allocated)
    # Prompt-input group members cannot each claim their full midpoint independently.
    prompt_group = [
        f
        for f in allocated
        if f.rule_id
        in {
            "excessive_prompt_tokens",
            "repeated_prompt_prefixes",
            "low_cache_utilization",
            "rag_context_inflation",
        }
    ]
    assert prompt_group
    prompt_raw = sum(
        ((f.projected_savings_usd_low or 0) + (f.projected_savings_usd_high or 0)) / 2
        for f in prompt_group
    )
    prompt_alloc = sum(f.allocated_savings_usd or 0 for f in prompt_group)
    assert prompt_alloc < prompt_raw


def test_ranking_orders_by_score() -> None:
    ruleset = load_ruleset()
    findings = evaluate_ruleset(ruleset, build_context(metrics=_rich_metrics()))
    allocated, _, _ = allocate_savings(findings, ruleset)
    ranked = rank_findings(allocated)
    scores = [f.rank_score or 0 for f in ranked]
    assert scores == sorted(scores, reverse=True)


def test_what_if_simulator_is_conservative() -> None:
    context = build_context(metrics=_rich_metrics())
    result = simulate_scenario(
        WhatIfScenarioRequest(
            scenario=WhatIfScenarioKind.INPUT_TOKEN_REDUCTION, reduction_fraction=0.2
        ),
        context,
        conservative_factor=0.7,
    )
    assert result.savings_guaranteed is False
    assert result.baseline_spend_usd == 1000.0
    assert result.projected_savings_usd_low is not None
    assert result.projected_savings_usd_high is not None
    # high = 1000 * 0.2 * 0.7 = 140; low = 1000 * 0.12 * 0.7 = 84
    assert result.projected_savings_usd_high == pytest.approx(140.0)
    assert result.projected_savings_usd_low == pytest.approx(84.0)


def test_service_report_never_auto_applies() -> None:
    service = RecommendationEngineService()
    report = service.evaluate(build_context(metrics=_rich_metrics()))
    assert report.auto_applied is False
    assert report.double_counting_prevented is True
    assert len(report.findings) == 12
    assert len(report.what_if_results) == 6
    assert all(not f.savings_guaranteed for f in report.findings)
    assert all(not w.savings_guaranteed for w in report.what_if_results)
    assert report.total_allocated_savings_usd is not None
    assert report.total_raw_projected_savings_usd is not None
    assert report.total_allocated_savings_usd <= report.total_raw_projected_savings_usd
