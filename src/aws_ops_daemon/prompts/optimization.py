"""Deterministic prompt optimization recommendations with estimated token savings.

Never calls an LLM. Savings are projected ranges from observed evidence only.
"""

from __future__ import annotations

import uuid
from collections import defaultdict

from aws_ops_daemon.config.models import PromptAnalyticsSettings
from aws_ops_daemon.prompts.models import (
    ContextBloatFinding,
    DuplicatePromptFinding,
    ExpensivePromptFinding,
    GrowthFinding,
    NormalizedInvocationRecord,
    PromptOptimizationRecommendation,
    SpenderAttribution,
)


def build_prompt_optimization_recommendations(
    records: list[NormalizedInvocationRecord],
    *,
    settings: PromptAnalyticsSettings,
    expensive_prompts: list[ExpensivePromptFinding],
    duplicates: list[DuplicatePromptFinding],
    growth: list[GrowthFinding],
    bloat: list[ContextBloatFinding],
    expensive_applications: list[SpenderAttribution],
) -> list[PromptOptimizationRecommendation]:
    recs: list[PromptOptimizationRecommendation] = []
    recs.extend(_from_expensive_prompts(expensive_prompts))
    recs.extend(_from_duplicates(duplicates, records))
    recs.extend(_from_growth(growth))
    recs.extend(_from_bloat(bloat, settings))
    recs.extend(_from_cache_opportunity(records))
    recs.extend(_from_session_amplification(records, settings))
    recs.extend(_from_expensive_apps(expensive_applications))
    recs.sort(
        key=lambda r: (
            -(r.estimated_token_savings_high or 0),
            -(r.estimated_usd_savings_high or 0.0),
        )
    )
    return recs[:50]


def _from_expensive_prompts(
    findings: list[ExpensivePromptFinding],
) -> list[PromptOptimizationRecommendation]:
    out: list[PromptOptimizationRecommendation] = []
    for finding in findings[:15]:
        avg_in = finding.total_input_tokens / max(finding.invocation_count, 1)
        # Conservative: 15–40% of average input tokens reducible on expensive templates.
        low = int(avg_in * 0.15 * finding.invocation_count)
        high = int(avg_in * 0.40 * finding.invocation_count)
        out.append(
            PromptOptimizationRecommendation(
                recommendation_id=str(uuid.uuid4()),
                category="expensive_prompt_template",
                title="Optimize expensive prompt template",
                subject=finding.prompt_template_fingerprint
                or finding.prompt_template_id
                or finding.finding_id,
                application=finding.application,
                model_id=finding.model_id,
                estimated_token_savings_low=low,
                estimated_token_savings_high=high,
                estimated_usd_savings_low=_usd_slice(finding.total_estimated_usd, 0.15),
                estimated_usd_savings_high=_usd_slice(finding.total_estimated_usd, 0.40),
                confidence="medium" if finding.total_estimated_usd is not None else "low",
                evidence={
                    "invocation_count": finding.invocation_count,
                    "total_input_tokens": finding.total_input_tokens,
                    "rank_basis": finding.rank_basis,
                },
                remediation_steps=[
                    "Trim static system instructions; move rare policy text behind retrieval.",
                    "Cap conversation history and strip redundant tool/RAG payloads.",
                    "Re-measure input-token distributions on a holdout sample before rollout.",
                ],
            )
        )
    return out


def _from_duplicates(
    duplicates: list[DuplicatePromptFinding],
    records: list[NormalizedInvocationRecord],
) -> list[PromptOptimizationRecommendation]:
    out: list[PromptOptimizationRecommendation] = []
    by_fp = {r.prompt_prefix_fingerprint: r for r in records if r.prompt_prefix_fingerprint}
    for finding in duplicates:
        if finding.fingerprint_kind != "prefix":
            continue
        sample = by_fp.get(finding.fingerprint)
        avg_in = float(sample.input_tokens or 0) if sample else 0.0
        # Repeated prefixes: cache or dedupe could save most of the repeated prefix share.
        low = int(avg_in * 0.20 * max(finding.occurrence_count - 1, 0))
        high = int(avg_in * 0.55 * max(finding.occurrence_count - 1, 0))
        out.append(
            PromptOptimizationRecommendation(
                recommendation_id=str(uuid.uuid4()),
                category="prompt_caching_or_dedupe",
                title="Enable prompt caching / dedupe for repeated prefixes",
                subject=finding.fingerprint,
                application=finding.application,
                model_id=finding.model_id,
                estimated_token_savings_low=low,
                estimated_token_savings_high=high,
                confidence="medium",
                evidence={
                    "occurrence_count": finding.occurrence_count,
                    "fingerprint_kind": finding.fingerprint_kind,
                },
                remediation_steps=[
                    "Stabilize static prefix ordering so cache keys remain consistent.",
                    "Deduplicate identical requests at the application layer when safe.",
                    "Track cache_read_tokens after enabling caching; do not assume savings.",
                ],
            )
        )
    return out[:10]


def _from_growth(growth: list[GrowthFinding]) -> list[PromptOptimizationRecommendation]:
    out: list[PromptOptimizationRecommendation] = []
    for finding in growth:
        if finding.growth_type == "system_prompt_size":
            # Approximate tokens ≈ chars/4 for Latin prompts (estimated, not measured).
            high = int(max(finding.max_value - finding.threshold, 0) / 4.0)
            low = int(high * 0.4)
            out.append(
                PromptOptimizationRecommendation(
                    recommendation_id=str(uuid.uuid4()),
                    category="system_prompt_bloat",
                    title="Reduce oversized system instructions",
                    subject=finding.subject,
                    estimated_token_savings_low=low,
                    estimated_token_savings_high=high,
                    confidence="low",
                    evidence={
                        "max_chars": finding.max_value,
                        "threshold_chars": finding.threshold,
                        "token_estimate_method": "chars_div_4",
                    },
                    remediation_steps=[
                        "Modularize system prompts; load rarely used clauses on demand.",
                        "Remove duplicated policy text across templates.",
                    ],
                )
            )
        elif finding.growth_type == "conversation_history":
            out.append(
                PromptOptimizationRecommendation(
                    recommendation_id=str(uuid.uuid4()),
                    category="history_inflation",
                    title="Cap conversation history growth",
                    subject=finding.subject,
                    estimated_token_savings_low=None,
                    estimated_token_savings_high=None,
                    confidence="medium",
                    evidence={
                        "max_history_messages": finding.max_value,
                        "threshold": finding.threshold,
                    },
                    remediation_steps=[
                        "Summarize or truncate older turns before model calls.",
                        "Keep only task-critical messages in the active window.",
                    ],
                )
            )
    return out


def _from_bloat(
    bloat: list[ContextBloatFinding],
    settings: PromptAnalyticsSettings,
) -> list[PromptOptimizationRecommendation]:
    out: list[PromptOptimizationRecommendation] = []
    for finding in bloat[:20]:
        if finding.bloat_type == "output":
            excess = max(finding.value - finding.threshold, 0.0)
            out.append(
                PromptOptimizationRecommendation(
                    recommendation_id=str(uuid.uuid4()),
                    category="excessive_output",
                    title="Limit excessive output / reasoning generation",
                    subject=finding.subject,
                    estimated_token_savings_low=int(excess * 0.5),
                    estimated_token_savings_high=int(excess),
                    confidence="medium",
                    evidence={"output_tokens": finding.value, "threshold": finding.threshold},
                    remediation_steps=[
                        "Set max_tokens / stop sequences appropriate to the task.",
                        "Prefer structured short answers when full reasoning is not required.",
                    ],
                )
            )
        elif finding.bloat_type in {"tools", "tool_results", "rag_context"}:
            out.append(
                PromptOptimizationRecommendation(
                    recommendation_id=str(uuid.uuid4()),
                    category=f"context_bloat_{finding.bloat_type}",
                    title=f"Reduce {finding.bloat_type.replace('_', ' ')} context",
                    subject=finding.subject,
                    confidence="medium",
                    evidence={"value": finding.value, "threshold": finding.threshold},
                    remediation_steps=[
                        "Trim tool schemas to only tools needed for the request.",
                        "Truncate tool results and RAG passages before model calls.",
                    ],
                )
            )
    return out


def _from_cache_opportunity(
    records: list[NormalizedInvocationRecord],
) -> list[PromptOptimizationRecommendation]:
    eligible = [
        r
        for r in records
        if (r.input_tokens or 0) > 2000
        and (r.cache_read_tokens or 0) == 0
        and (r.system_prompt_chars or 0) > 1000
    ]
    if len(eligible) < 3:
        return []
    tokens = sum(r.input_tokens or 0 for r in eligible)
    return [
        PromptOptimizationRecommendation(
            recommendation_id=str(uuid.uuid4()),
            category="cache_underutilized",
            title="Adopt prompt caching for large static prefixes",
            subject="cache-eligible-invocations",
            estimated_token_savings_low=int(tokens * 0.10),
            estimated_token_savings_high=int(tokens * 0.35),
            confidence="medium",
            evidence={"eligible_invocations": len(eligible), "eligible_input_tokens": tokens},
            remediation_steps=[
                "Mark stable system/tool prefixes as cacheable where the API supports it.",
                "Measure cache_hit_rate after enablement before claiming savings.",
            ],
        )
    ]


def _from_session_amplification(
    records: list[NormalizedInvocationRecord],
    settings: PromptAnalyticsSettings,
) -> list[PromptOptimizationRecommendation]:
    by_session: dict[str, list[NormalizedInvocationRecord]] = defaultdict(list)
    for record in records:
        if record.session_id:
            by_session[record.session_id].append(record)
    hot = {
        sid: items
        for sid, items in by_session.items()
        if len(items) >= settings.excessive_model_calls_per_session_threshold
    }
    if not hot:
        return []
    total_extra = sum(
        max(len(items) - 1, 0) * int(statistics_mean_input(items))
        for items in hot.values()
    )
    return [
        PromptOptimizationRecommendation(
            recommendation_id=str(uuid.uuid4()),
            category="excessive_model_calls_per_session",
            title="Reduce multi-call amplification within sessions",
            subject="sessions",
            estimated_token_savings_low=int(total_extra * 0.2),
            estimated_token_savings_high=int(total_extra * 0.5),
            confidence="medium",
            evidence={
                "hot_sessions": len(hot),
                "threshold": settings.excessive_model_calls_per_session_threshold,
            },
            remediation_steps=[
                "Batch tool use or collapse planner loops that re-invoke the model.",
                "Cache intermediate results inside the session instead of re-prompting.",
            ],
        )
    ]


def _from_expensive_apps(
    apps: list[SpenderAttribution],
) -> list[PromptOptimizationRecommendation]:
    out: list[PromptOptimizationRecommendation] = []
    for app in apps[:5]:
        if app.subject == "unattributed-application":
            continue
        out.append(
            PromptOptimizationRecommendation(
                recommendation_id=str(uuid.uuid4()),
                category="expensive_application",
                title=f"Review high-spend application '{app.subject}'",
                subject=app.subject,
                application=app.subject,
                estimated_usd_savings_low=_usd_slice(app.total_estimated_usd, 0.10),
                estimated_usd_savings_high=_usd_slice(app.total_estimated_usd, 0.30),
                confidence="low",
                evidence={
                    "invocation_count": app.invocation_count,
                    "total_tokens": app.total_tokens,
                    "avg_model_calls_per_session": app.avg_model_calls_per_session,
                },
                remediation_steps=[
                    "Identify top templates and sessions for the application.",
                    "Apply caching, history caps, and model routing for simple paths.",
                ],
            )
        )
    return out


def statistics_mean_input(items: list[NormalizedInvocationRecord]) -> float:
    vals = [float(r.input_tokens) for r in items if r.input_tokens is not None]
    if not vals:
        return 0.0
    return sum(vals) / len(vals)


def _usd_slice(total: float | None, fraction: float) -> float | None:
    if total is None:
        return None
    return float(total) * fraction
