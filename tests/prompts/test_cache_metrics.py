from datetime import UTC, datetime

from aws_ops_daemon.config.models import PromptAnalyticsSettings
from aws_ops_daemon.prompts.analytics import compute_cache_metrics, compute_prompt_snapshot_metrics
from aws_ops_daemon.prompts.models import (
    CoverageReport,
    InvocationOperation,
    LogSourceKind,
    NormalizedInvocationRecord,
    UntrustedContentPolicy,
)


def _record(**kwargs) -> NormalizedInvocationRecord:
    base = dict(
        record_id="r1",
        request_id="req",
        model_id="model",
        operation=InvocationOperation.CONVERSE,
        timestamp=datetime.now(UTC),
        source_kind=LogSourceKind.SYNTHETIC,
        content_policy=UntrustedContentPolicy.FINGERPRINT_ONLY,
        input_tokens=1000,
        output_tokens=100,
        cache_read_tokens=0,
        cache_write_tokens=0,
    )
    base.update(kwargs)
    return NormalizedInvocationRecord(**base)


def test_cache_hit_rate_formula() -> None:
    records = [
        _record(record_id="a", cache_read_tokens=400, input_tokens=1000),
        _record(record_id="b", cache_read_tokens=100, input_tokens=500, cache_write_tokens=50),
    ]
    metrics = compute_cache_metrics(records)
    # cache_read=500, input=1500, non_cache=1000, hit_rate=500/1500
    assert metrics["cache_read_tokens"] == 500
    assert metrics["cache_write_tokens"] == 50
    assert abs(metrics["cache_hit_rate"] - (500 / 1500)) < 1e-9
    assert metrics["cache_eligible_input_tokens"] == 1500


def test_prompt_snapshot_metrics_include_rule_keys() -> None:
    records = [
        _record(record_id="a", input_tokens=9000, output_tokens=100, estimated_usd=1.5),
        _record(record_id="b", input_tokens=1000, output_tokens=50, estimated_usd=0.5),
    ]
    metrics = compute_prompt_snapshot_metrics(
        records,
        expensive=[],
        duplicates=[],
        growth=[],
        bloat=[],
        spenders=[],
        expensive_users=[],
        expensive_applications=[],
        correlations=[],
        optimization=[],
        distributions=[],
        coverage=CoverageReport(records_parsed=2),
        settings=PromptAnalyticsSettings(),
    )
    assert metrics["avg_input_tokens"] == 5000
    assert metrics["p95_input_tokens"] >= metrics["avg_input_tokens"]
    assert metrics["estimated_input_token_spend_usd"] > 0
    assert "cache_hit_rate" in metrics
