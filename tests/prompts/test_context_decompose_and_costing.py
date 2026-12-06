"""Tests for context decomposition, costing, correlations, and optimization."""

from __future__ import annotations

from aws_ops_daemon.config.models import PromptAnalyticsSettings
from aws_ops_daemon.finops.models import ModelPriceRate, PriceAvailability
from aws_ops_daemon.finops.pricing.catalog import PricingCatalog
from aws_ops_daemon.prompts.analytics import analyze_invocation_records
from aws_ops_daemon.prompts.context_decompose import decompose_input_context_tokens
from aws_ops_daemon.prompts.correlations import build_prompt_correlations
from aws_ops_daemon.prompts.costing import attach_invocation_cost_estimates
from aws_ops_daemon.prompts.fingerprint import HmacFingerprinter
from aws_ops_daemon.prompts.models import LogSourceKind, TokenCountBasis
from aws_ops_daemon.prompts.parsing import parse_invocation_log_event
from aws_ops_daemon.schemas.common import MissingDataState
from tests.prompts.synthetic import converse_event


def test_decompose_allocates_measured_input_by_char_share() -> None:
    components = decompose_input_context_tokens(
        measured_input_tokens=1000,
        measured_output_tokens=50,
        system_prompt_chars=400,
        user_prompt_chars=100,
        history_chars=300,
        rag_context_chars=100,
        tool_definition_chars_proxy=50,
        tool_result_chars=50,
    )
    assert components.basis == TokenCountBasis.MIXED
    assert components.measured_input_tokens == 1000
    assert components.measured_output_tokens == 50
    allocated = sum(
        v
        for v in (
            components.estimated_system_tokens,
            components.estimated_user_tokens,
            components.estimated_history_tokens,
            components.estimated_rag_tokens,
            components.estimated_tool_definition_tokens,
            components.estimated_tool_result_tokens,
            components.estimated_other_tokens or 0,
        )
        if v is not None
    )
    assert allocated == 1000
    assert components.estimated_system_tokens == 400
    assert components.estimated_history_tokens == 300


def test_decompose_marks_missing_without_measured_input() -> None:
    components = decompose_input_context_tokens(
        measured_input_tokens=None,
        system_prompt_chars=100,
    )
    assert components.basis == TokenCountBasis.MISSING
    assert components.estimated_system_tokens is None


def test_normalize_sets_session_template_and_decomposition() -> None:
    settings = PromptAnalyticsSettings(allow_content_inspection=False)
    fp = HmacFingerprinter(key=b"decompose-key", prefix_chars=64)
    record = parse_invocation_log_event(
        converse_event(
            system="S" * 200,
            user_text="U" * 50,
            history=[{"role": "assistant", "content": [{"text": "H" * 100}]}],
            input_tokens=400,
            output_tokens=20,
            session_id="sess-abc",
            prompt_template_id="tmpl-order-summary",
        ),
        settings=settings,
        fingerprinter=fp,
        source_kind=LogSourceKind.SYNTHETIC,
    )
    assert record.session_id == "sess-abc"
    assert record.prompt_template_id == "tmpl-order-summary"
    assert record.input_token_basis == TokenCountBasis.MEASURED
    assert record.output_token_basis == TokenCountBasis.MEASURED
    assert record.context_components is not None
    assert record.context_components.measured_input_tokens == 400
    assert record.context_components.basis == TokenCountBasis.MIXED
    assert record.redacted_preview is None
    assert record.raw_content_persisted is False


def test_content_inspection_redacts_without_raw_persist() -> None:
    settings = PromptAnalyticsSettings(allow_content_inspection=True, persist_raw_content=False)
    fp = HmacFingerprinter(key=b"inspect-key", prefix_chars=64)
    record = parse_invocation_log_event(
        converse_event(user_text="secret AKIAIOSFODNN7EXAMPLE"),
        settings=settings,
        fingerprinter=fp,
        source_kind=LogSourceKind.SYNTHETIC,
    )
    assert record.redacted_preview is not None
    assert "AKIA" not in record.redacted_preview
    assert record.raw_content_persisted is False


def test_attach_pricing_estimates_uses_verified_rates_only() -> None:
    settings = PromptAnalyticsSettings()
    fp = HmacFingerprinter(key=b"cost-key", prefix_chars=64)
    record = parse_invocation_log_event(
        converse_event(input_tokens=1000, output_tokens=500),
        settings=settings,
        fingerprinter=fp,
        source_kind=LogSourceKind.SYNTHETIC,
    )
    catalog = PricingCatalog(
        catalog_version="test-v1",
        rates=[
            ModelPriceRate(
                catalog_version="test-v1",
                service_code="AmazonBedrock",
                region="us-east-1",
                model_id="anthropic.claude-3-haiku-20240307-v1:0",
                unit="1K input tokens",
                rate_usd=0.25,
                availability=PriceAvailability.VERIFIED,
                cache_read_rate_usd=0.03,
                cache_write_rate_usd=0.30,
            ),
            ModelPriceRate(
                catalog_version="test-v1",
                service_code="AmazonBedrock",
                region="us-east-1",
                model_id="anthropic.claude-3-haiku-20240307-v1:0",
                unit="1K output tokens",
                rate_usd=1.25,
                availability=PriceAvailability.VERIFIED,
            ),
        ],
    )
    updated = attach_invocation_cost_estimates([record], catalog, default_region="us-east-1")
    assert updated[0].estimated_usd_status == MissingDataState.AVAILABLE
    assert updated[0].estimated_usd is not None
    assert updated[0].estimated_input_cost_usd == 0.25
    assert updated[0].estimated_output_cost_usd == 0.625


def test_analytics_ranked_reports_correlations_and_optimizations() -> None:
    settings = PromptAnalyticsSettings(
        expensive_prompt_top_n=10,
        expensive_user_top_n=10,
        expensive_application_top_n=10,
        duplicate_similarity_min_count=2,
        excessive_output_tokens_threshold=4000,
        excessive_tool_definitions_threshold=20,
        system_prompt_growth_chars_threshold=1000,
        history_message_count_threshold=40,
        excessive_model_calls_per_session_threshold=3,
        abnormal_user_token_multiplier=2.0,
    )
    fp = HmacFingerprinter(key=b"analytics-ext-key", prefix_chars=128)
    events = []
    for i in range(5):
        events.append(
            converse_event(
                request_id=f"hot-{i}",
                session_id="sess-hot",
                prompt_template_id="tmpl-hot",
                application="checkout",
                user_text=f"Static prefix shared content {i}",
                system="You are helpful. " * 600,
                input_tokens=5000 + i * 10,
                output_tokens=4500,
                latency_ms=200 + i * 20,
            )
        )
    # Lightweight user / app for contrast
    events.append(
        converse_event(
            request_id="light-1",
            session_id="sess-light",
            prompt_template_id="tmpl-light",
            application="research",
            principal_arn="arn:aws:iam::111122223333:user/analyst",
            user_text="tiny",
            system="short",
            input_tokens=20,
            output_tokens=10,
            latency_ms=50,
        )
    )
    # Duplicate prefix / request amplification
    events.append(
        converse_event(
            request_id="hot-dup",
            session_id="sess-hot",
            prompt_template_id="tmpl-hot",
            application="checkout",
            user_text="Static prefix shared content 0",
            system="You are helpful. " * 600,
            input_tokens=5000,
            output_tokens=4500,
            tools=[{"toolSpec": {"name": f"t{i}"}} for i in range(25)],
        )
    )

    records = []
    for i, event in enumerate(events):
        rec = parse_invocation_log_event(
            event,
            settings=settings,
            fingerprinter=fp,
            source_kind=LogSourceKind.SYNTHETIC,
            estimated_usd=2.0 if i < 5 else (0.01 if i == 5 else 2.0),
            estimated_usd_status=MissingDataState.AVAILABLE,
        )
        records.append(rec)

    result = analyze_invocation_records(records, settings)
    assert len(result["expensive_prompts"]) >= 1
    assert any(p.prompt_template_id == "tmpl-hot" for p in result["expensive_prompts"])
    assert len(result["expensive_users"]) >= 1
    assert len(result["expensive_applications"]) >= 1
    assert any(a.subject == "checkout" for a in result["expensive_applications"])
    assert any(
        g.growth_type == "excessive_model_calls_per_session" for g in result["growth_findings"]
    )
    assert result["correlations"]
    assert result["optimization_recommendations"]
    assert any(
        r.estimated_token_savings_high and r.estimated_token_savings_high > 0
        for r in result["optimization_recommendations"]
    )
    metrics = result["snapshot_metrics"]
    assert metrics["expensive_application_findings"] >= 1
    assert metrics["distinct_sessions"] >= 2
    assert metrics["projected_token_savings_high"] >= 0

    correlations = build_prompt_correlations(records)
    assert any(c.driver == "input_tokens" for c in correlations)
