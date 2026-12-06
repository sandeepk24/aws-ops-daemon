"""Invocation-log analytics: cost, growth, duplicates, bloat, distributions, coverage."""

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict

from aws_ops_daemon.config.models import PromptAnalyticsSettings
from aws_ops_daemon.prompts.models import (
    ContextBloatFinding,
    CoverageReport,
    DistributionSummary,
    DuplicatePromptFinding,
    ExpensivePromptFinding,
    GrowthFinding,
    NormalizedInvocationRecord,
    PrincipalKind,
    SpenderAttribution,
)
from aws_ops_daemon.schemas.common import MissingDataState


def analyze_invocation_records(
    records: list[NormalizedInvocationRecord],
    settings: PromptAnalyticsSettings,
    *,
    coverage_seed: CoverageReport | None = None,
) -> dict[str, object]:
    expensive = find_expensive_prompts(records, settings)
    spenders = attribute_top_spenders(records)
    growth = find_growth_issues(records, settings)
    duplicates = find_duplicates(records, settings)
    bloat = find_context_bloat(records, settings)
    distributions = build_distributions(records)
    coverage = build_coverage_report(records, seed=coverage_seed)
    snapshot_metrics = compute_prompt_snapshot_metrics(
        records,
        expensive=expensive,
        duplicates=duplicates,
        growth=growth,
        bloat=bloat,
        spenders=spenders,
        distributions=distributions,
        coverage=coverage,
        settings=settings,
    )
    return {
        "expensive_prompts": expensive,
        "top_spenders": spenders,
        "growth_findings": growth,
        "duplicates": duplicates,
        "context_bloat": bloat,
        "distributions": distributions,
        "coverage": coverage,
        "snapshot_metrics": snapshot_metrics,
    }


def compute_cache_metrics(records: list[NormalizedInvocationRecord]) -> dict[str, float]:
    """Derive prompt-cache utilization metrics from parsed token fields.

    Formula (documented):
      cache_hit_rate = cache_read / max(cache_read + non_cache_input, 1)
      where non_cache_input = max(sum(input_tokens) - cache_read, 0)
    Eligible tokens are input tokens on records that observed any cache activity.
    """
    cache_read = float(sum(r.cache_read_tokens or 0 for r in records))
    cache_write = float(sum(r.cache_write_tokens or 0 for r in records))
    input_tokens = float(sum(r.input_tokens or 0 for r in records))
    non_cache_input = max(input_tokens - cache_read, 0.0)
    denom = max(cache_read + non_cache_input, 1.0)
    eligible = float(
        sum(
            (r.input_tokens or 0)
            for r in records
            if (r.cache_read_tokens or 0) > 0 or (r.cache_write_tokens or 0) > 0
        )
    )
    return {
        "cache_read_tokens": cache_read,
        "cache_write_tokens": cache_write,
        "cache_hit_rate": cache_read / denom,
        "cache_eligible_input_tokens": eligible,
    }


def compute_prompt_snapshot_metrics(
    records: list[NormalizedInvocationRecord],
    *,
    expensive: list,
    duplicates: list,
    growth: list,
    bloat: list,
    spenders: list,
    distributions: list[DistributionSummary],
    coverage: CoverageReport,
    settings: PromptAnalyticsSettings,
) -> dict[str, float]:
    input_vals = [float(r.input_tokens) for r in records if r.input_tokens is not None]
    output_vals = [float(r.output_tokens) for r in records if r.output_tokens is not None]
    estimated = [float(r.estimated_usd) for r in records if r.estimated_usd is not None]
    metrics: dict[str, float] = {
        "records_parsed": float(len(records)),
        "expensive_prompt_findings": float(len(expensive)),
        "top_spender_rows": float(len(spenders)),
        "growth_findings": float(len(growth)),
        "duplicate_findings": float(len(duplicates)),
        "context_bloat_findings": float(len(bloat)),
        "missing_model_id": float(coverage.missing_model_id),
        "unattributed_estimated_cost_records": float(coverage.unattributed_estimated_cost_records),
        "sources_missing_logs": float(coverage.sources_missing_logs),
        "persist_raw_content": 1.0 if settings.persist_raw_content else 0.0,
        **compute_cache_metrics(records),
    }
    if input_vals:
        ordered = sorted(input_vals)
        metrics["avg_input_tokens"] = sum(ordered) / len(ordered)
        metrics["p95_input_tokens"] = _percentile(ordered, 95)
    if output_vals:
        ordered = sorted(output_vals)
        metrics["avg_output_tokens"] = sum(ordered) / len(ordered)
        metrics["p95_output_tokens"] = _percentile(ordered, 95)
    if estimated:
        metrics["estimated_spend_usd"] = float(sum(estimated))
        # Without per-token price split on records, attribute estimated spend
        # proportionally by token counts when both sides exist.
        in_sum = sum(input_vals) if input_vals else 0.0
        out_sum = sum(output_vals) if output_vals else 0.0
        token_sum = in_sum + out_sum
        if token_sum > 0:
            metrics["estimated_input_token_spend_usd"] = metrics["estimated_spend_usd"] * (
                in_sum / token_sum
            )
            metrics["estimated_output_token_spend_usd"] = metrics["estimated_spend_usd"] * (
                out_sum / token_sum
            )
    prefix_dups = [d for d in duplicates if getattr(d, "fingerprint_kind", "") == "prefix"]
    if records:
        metrics["repeated_prefix_share"] = float(len(prefix_dups)) / float(max(len(records), 1))
    # Preserve distribution means when present.
    for dist in distributions:
        if dist.mean is not None and dist.sample_count > 0:
            metrics[f"dist_{dist.metric_name}_mean"] = float(dist.mean)
            if dist.p95 is not None:
                metrics[f"dist_{dist.metric_name}_p95"] = float(dist.p95)
    return metrics


def find_expensive_prompts(
    records: list[NormalizedInvocationRecord],
    settings: PromptAnalyticsSettings,
) -> list[ExpensivePromptFinding]:
    grouped: dict[str, list[NormalizedInvocationRecord]] = defaultdict(list)
    for record in records:
        key = record.prompt_template_fingerprint or record.prompt_fingerprint or record.record_id
        grouped[key].append(record)

    findings: list[ExpensivePromptFinding] = []
    for key, items in grouped.items():
        total_in = sum(r.input_tokens or 0 for r in items)
        total_out = sum(r.output_tokens or 0 for r in items)
        usd_values = [r.estimated_usd for r in items if r.estimated_usd is not None]
        total_usd = sum(usd_values) if usd_values else None
        latencies = [r.latency_ms for r in items if r.latency_ms is not None]
        rank_basis = "estimated_usd" if total_usd is not None else "token_proxy"
        score = total_usd if total_usd is not None else float(total_in + total_out)
        findings.append(
            ExpensivePromptFinding(
                finding_id=str(uuid.uuid4()),
                prompt_template_fingerprint=items[0].prompt_template_fingerprint,
                prompt_fingerprint=items[0].prompt_fingerprint,
                model_id=items[0].model_id,
                application=items[0].application,
                invocation_count=len(items),
                total_input_tokens=total_in,
                total_output_tokens=total_out,
                total_estimated_usd=total_usd,
                avg_latency_ms=(sum(latencies) / len(latencies)) if latencies else None,
                rank_basis=rank_basis,
                evidence={"score": score, "sample_record_id": items[0].record_id},
            )
        )
    findings.sort(
        key=lambda f: (
            f.total_estimated_usd is None,
            -(f.total_estimated_usd or 0.0),
            -(f.total_input_tokens + f.total_output_tokens),
        )
    )
    return findings[: settings.expensive_prompt_top_n]


def attribute_top_spenders(records: list[NormalizedInvocationRecord]) -> list[SpenderAttribution]:
    by_principal: dict[str, list[NormalizedInvocationRecord]] = defaultdict(list)
    by_app: dict[str, list[NormalizedInvocationRecord]] = defaultdict(list)
    for record in records:
        if record.principal_fingerprint:
            by_principal[record.principal_fingerprint].append(record)
        app = record.application or "unattributed-application"
        by_app[app].append(record)

    results: list[SpenderAttribution] = []
    for fingerprint, items in by_principal.items():
        kind = items[0].principal_kind
        identity_inference = (
            "shared_role_only; individual user identity is not inferred from role sessions"
            if kind in {PrincipalKind.SHARED_ROLE, PrincipalKind.ASSUMED_ROLE}
            else "pseudonymous_principal_fingerprint"
        )
        results.append(_spender_row("principal_fingerprint", fingerprint, items, kind, identity_inference))
    for app, items in by_app.items():
        results.append(
            _spender_row(
                "application",
                app,
                items,
                None,
                "application metadata attribution",
            )
        )
    results.sort(
        key=lambda row: (
            row.total_estimated_usd is None,
            -(row.total_estimated_usd or 0.0),
            -row.total_tokens,
        )
    )
    return results[:50]


def _spender_row(
    subject_kind: str,
    subject: str,
    items: list[NormalizedInvocationRecord],
    principal_kind: PrincipalKind | None,
    identity_inference: str,
) -> SpenderAttribution:
    usd_values = [r.estimated_usd for r in items if r.estimated_usd is not None]
    tokens = sum((r.input_tokens or 0) + (r.output_tokens or 0) for r in items)
    return SpenderAttribution(
        grain_key=f"{subject_kind}:{subject}",
        subject_kind=subject_kind,
        subject=subject,
        principal_kind=principal_kind,
        invocation_count=len(items),
        total_estimated_usd=sum(usd_values) if usd_values else None,
        total_tokens=tokens,
        identity_inference=identity_inference,
        evidence={"models": sorted({r.model_id for r in items if r.model_id})},
    )


def find_growth_issues(
    records: list[NormalizedInvocationRecord],
    settings: PromptAnalyticsSettings,
) -> list[GrowthFinding]:
    findings: list[GrowthFinding] = []
    system_sizes = [r.system_prompt_chars for r in records if r.system_prompt_chars is not None]
    if system_sizes:
        max_system = max(system_sizes)
        if max_system >= settings.system_prompt_growth_chars_threshold:
            findings.append(
                GrowthFinding(
                    finding_id=str(uuid.uuid4()),
                    growth_type="system_prompt_size",
                    subject="system_prompt",
                    max_value=float(max_system),
                    median_value=float(statistics.median(system_sizes)),
                    threshold=float(settings.system_prompt_growth_chars_threshold),
                    message=(
                        f"System prompt size reached {max_system} chars "
                        f"(threshold {settings.system_prompt_growth_chars_threshold})."
                    ),
                    evidence={"samples": len(system_sizes)},
                )
            )
    history_counts = [r.history_message_count for r in records if r.history_message_count is not None]
    history_chars = [r.history_chars for r in records if r.history_chars is not None]
    if history_counts and max(history_counts) >= settings.history_message_count_threshold:
        findings.append(
            GrowthFinding(
                finding_id=str(uuid.uuid4()),
                growth_type="conversation_history",
                subject="history_message_count",
                max_value=float(max(history_counts)),
                median_value=float(statistics.median(history_counts)),
                threshold=float(settings.history_message_count_threshold),
                message=(
                    f"Conversation history grew to {max(history_counts)} messages "
                    f"(threshold {settings.history_message_count_threshold})."
                ),
                evidence={
                    "max_history_chars": max(history_chars) if history_chars else None,
                    "samples": len(history_counts),
                },
            )
        )
    return findings


def find_duplicates(
    records: list[NormalizedInvocationRecord],
    settings: PromptAnalyticsSettings,
) -> list[DuplicatePromptFinding]:
    findings: list[DuplicatePromptFinding] = []
    for kind, getter in (
        ("full_request", lambda r: r.full_request_fingerprint),
        ("prompt", lambda r: r.prompt_fingerprint),
        ("prefix", lambda r: r.prompt_prefix_fingerprint),
    ):
        grouped: dict[str, list[NormalizedInvocationRecord]] = defaultdict(list)
        for record in records:
            fingerprint = getter(record)
            if fingerprint:
                grouped[fingerprint].append(record)
        for fingerprint, items in grouped.items():
            if len(items) < settings.duplicate_similarity_min_count:
                continue
            label = "duplicate requests" if kind == "full_request" else f"repeated {kind}"
            if kind == "prefix":
                label = "repeated static prompt prefixes"
            findings.append(
                DuplicatePromptFinding(
                    finding_id=str(uuid.uuid4()),
                    fingerprint=fingerprint,
                    fingerprint_kind=kind,
                    occurrence_count=len(items),
                    model_id=items[0].model_id,
                    application=items[0].application,
                    message=f"{label}: {len(items)} occurrences via keyed HMAC fingerprint",
                    evidence={"sample_record_ids": [i.record_id for i in items[:5]]},
                )
            )
    findings.sort(key=lambda f: -f.occurrence_count)
    return findings


def find_context_bloat(
    records: list[NormalizedInvocationRecord],
    settings: PromptAnalyticsSettings,
) -> list[ContextBloatFinding]:
    findings: list[ContextBloatFinding] = []
    for record in records:
        subject = record.application or record.model_id or record.record_id
        checks = [
            (
                "tools",
                record.tool_definition_count,
                settings.excessive_tool_definitions_threshold,
                "Excessive tool definitions",
            ),
            (
                "tool_results",
                record.tool_result_chars,
                settings.excessive_tool_result_chars_threshold,
                "Excessive tool-result context",
            ),
            (
                "output",
                record.output_tokens,
                settings.excessive_output_tokens_threshold,
                "Excessive output generation",
            ),
            (
                "rag_context",
                record.rag_context_chars,
                settings.large_rag_context_chars_threshold,
                "Large RAG context contribution",
            ),
        ]
        for bloat_type, value, threshold, message in checks:
            if value is None:
                continue
            if value >= threshold:
                findings.append(
                    ContextBloatFinding(
                        finding_id=str(uuid.uuid4()),
                        bloat_type=bloat_type,
                        subject=subject,
                        value=float(value),
                        threshold=float(threshold),
                        message=f"{message}: {value} (threshold {threshold})",
                        evidence={"record_id": record.record_id, "model_id": record.model_id},
                    )
                )
    return findings


def build_distributions(records: list[NormalizedInvocationRecord]) -> list[DistributionSummary]:
    return [
        _distribution("estimated_usd", [r.estimated_usd for r in records if r.estimated_usd is not None]),
        _distribution("latency_ms", [r.latency_ms for r in records if r.latency_ms is not None]),
        _distribution(
            "total_tokens",
            [
                float((r.input_tokens or 0) + (r.output_tokens or 0))
                for r in records
                if r.input_tokens is not None or r.output_tokens is not None
            ],
        ),
        _distribution(
            "prompt_cost_proxy_tokens",
            [float((r.input_tokens or 0) + (r.output_tokens or 0)) for r in records],
        ),
    ]


def _distribution(name: str, values: list[float]) -> DistributionSummary:
    if not values:
        return DistributionSummary(
            metric_name=name,
            sample_count=0,
            status=MissingDataState.MISSING,
            notes="no samples",
        )
    ordered = sorted(values)
    return DistributionSummary(
        metric_name=name,
        sample_count=len(ordered),
        p50=_percentile(ordered, 50),
        p95=_percentile(ordered, 95),
        p99=_percentile(ordered, 99),
        mean=sum(ordered) / len(ordered),
        status=MissingDataState.AVAILABLE,
        notes="computed from raw samples (not by averaging nested percentiles)",
    )


def _percentile(ordered: list[float], pct: float) -> float:
    if not ordered:
        return 0.0
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def build_coverage_report(
    records: list[NormalizedInvocationRecord],
    *,
    seed: CoverageReport | None = None,
) -> CoverageReport:
    report = seed or CoverageReport()
    report.records_parsed = len(records)
    report.records_failed = sum(1 for r in records if "invalid_json_object" in r.parse_warnings)
    report.missing_request_id = sum(1 for r in records if not r.request_id)
    report.missing_model_id = sum(1 for r in records if not r.model_id)
    report.missing_principal = sum(1 for r in records if not r.principal_fingerprint)
    report.missing_token_counts = sum(
        1 for r in records if r.input_tokens is None or r.output_tokens is None
    )
    report.missing_latency = sum(1 for r in records if r.latency_ms is None)
    report.missing_application_tag = sum(1 for r in records if not r.application)
    report.unattributed_estimated_cost_records = sum(
        1
        for r in records
        if r.estimated_usd_status != MissingDataState.AVAILABLE or r.estimated_usd is None
    )
    return report
