"""Conservative what-if simulator for recommendation scenarios."""

from __future__ import annotations

from aws_ops_daemon.recommendations.engine.models import (
    RecommendationFinding,
    WhatIfScenarioKind,
    WhatIfScenarioRequest,
    WhatIfScenarioResult,
)
from aws_ops_daemon.recommendations.engine.schema import RecommendationContext

# Findings whose savings overlap a given what-if scenario.
_SCENARIO_OVERLAP_RULES: dict[WhatIfScenarioKind, set[str]] = {
    WhatIfScenarioKind.MODEL_SUBSTITUTION: {"expensive_model_selection"},
    WhatIfScenarioKind.INPUT_TOKEN_REDUCTION: {
        "excessive_prompt_tokens",
        "repeated_prompt_prefixes",
        "low_cache_utilization",
        "rag_context_inflation",
    },
    WhatIfScenarioKind.OUTPUT_TOKEN_REDUCTION: {"oversized_outputs"},
    WhatIfScenarioKind.PROMPT_CACHING: {
        "low_cache_utilization",
        "repeated_prompt_prefixes",
        "excessive_prompt_tokens",
    },
    WhatIfScenarioKind.REDUCED_AGENT_INVOCATIONS: {
        "excessive_agent_iterations",
        "repeated_tool_calls",
        "unnecessary_retries",
    },
    WhatIfScenarioKind.RAG_CONTEXT_REDUCTION: {"rag_context_inflation", "excessive_prompt_tokens"},
}


def _baseline_spend(
    request: WhatIfScenarioRequest,
    context: RecommendationContext,
) -> float | None:
    if request.baseline_spend_usd is not None:
        return request.baseline_spend_usd
    metric_map = {
        WhatIfScenarioKind.MODEL_SUBSTITUTION: "estimated_model_spend_usd",
        WhatIfScenarioKind.INPUT_TOKEN_REDUCTION: "estimated_input_token_spend_usd",
        WhatIfScenarioKind.OUTPUT_TOKEN_REDUCTION: "estimated_output_token_spend_usd",
        WhatIfScenarioKind.PROMPT_CACHING: "estimated_input_token_spend_usd",
        WhatIfScenarioKind.REDUCED_AGENT_INVOCATIONS: "estimated_agent_spend_usd",
        WhatIfScenarioKind.RAG_CONTEXT_REDUCTION: "estimated_rag_context_spend_usd",
    }
    key = metric_map[request.scenario]
    if key in request.metric_overrides:
        return request.metric_overrides[key]
    return context.metrics.get(key)


def _raw_savings_fraction(request: WhatIfScenarioRequest) -> tuple[float, float, list[str]]:
    """Return (low, high) raw savings fractions before conservative_factor, plus assumptions."""
    assumptions: list[str] = []
    if request.scenario == WhatIfScenarioKind.MODEL_SUBSTITUTION:
        # Cost factor 0.6 => up to 40% reduction; use a haircut for low bound.
        # When metric_overrides include verified_rate_ratio (new/old), prefer that
        # over the opaque substitute_cost_factor so simulations track Pricing API evidence.
        rate_ratio = request.metric_overrides.get("verified_rate_ratio")
        if rate_ratio is not None and 0.05 <= rate_ratio <= 1.0:
            reduction = 1.0 - rate_ratio
            assumptions.append(
                f"Verified pricing rate ratio={rate_ratio:.3f} "
                "(substitute/current from AWS Pricing catalog evidence)."
            )
        else:
            reduction = 1.0 - request.substitute_cost_factor
            assumptions.append(
                f"Substitute model cost factor={request.substitute_cost_factor} "
                f"(raw reduction up to {reduction:.0%})."
            )
        assumptions.append("Quality impact is unknown; evaluate offline before routing changes.")
        assumptions.append("Savings are projected ranges only — never guaranteed.")
        return reduction * 0.5, reduction, assumptions

    if request.scenario == WhatIfScenarioKind.PROMPT_CACHING:
        # Cache hits typically bill a fraction of input tokens; assume 90% discount on hits.
        cache_discount = 0.9
        raw = request.cache_hit_rate * cache_discount
        assumptions.append(
            f"Assumed cache hit rate={request.cache_hit_rate:.0%} with {cache_discount:.0%} "
            "discount on cached tokens."
        )
        return raw * 0.6, raw, assumptions

    # Generic reduction scenarios.
    frac = request.reduction_fraction
    assumptions.append(f"Assumed {request.scenario.value} reduction fraction={frac:.0%}.")
    return frac * 0.6, frac, assumptions


def simulate_scenario(
    request: WhatIfScenarioRequest,
    context: RecommendationContext,
    *,
    conservative_factor: float,
    findings: list[RecommendationFinding] | None = None,
) -> WhatIfScenarioResult:
    baseline = _baseline_spend(request, context)
    notes = [
        "What-if results are conservative projections, not guaranteed savings.",
        "This simulator never applies remediations.",
    ]
    if baseline is None:
        return WhatIfScenarioResult(
            scenario=request.scenario,
            baseline_spend_usd=None,
            projected_spend_usd=None,
            projected_savings_usd_low=None,
            projected_savings_usd_high=None,
            conservative_factor=conservative_factor,
            savings_guaranteed=False,
            assumptions=["Baseline spend metric missing; scenario not computed."],
            overlapping_finding_ids=[],
            notes=notes,
        )

    low_frac, high_frac, assumptions = _raw_savings_fraction(request)
    low = baseline * low_frac * conservative_factor
    high = baseline * high_frac * conservative_factor
    # Use midpoint of projected savings for projected spend illustration.
    mid = (low + high) / 2.0
    projected_spend = max(0.0, baseline - mid)

    overlap_rules = _SCENARIO_OVERLAP_RULES.get(request.scenario, set())
    overlapping_ids: list[str] = []
    if findings:
        overlapping_ids = [
            f.finding_id for f in findings if f.rule_id in overlap_rules
        ]
        if overlapping_ids:
            notes.append(
                "Overlapping recommendation findings share the same cost base; "
                "do not add what-if savings on top of allocated finding savings."
            )

    return WhatIfScenarioResult(
        scenario=request.scenario,
        baseline_spend_usd=baseline,
        projected_spend_usd=projected_spend,
        projected_savings_usd_low=low,
        projected_savings_usd_high=high,
        conservative_factor=conservative_factor,
        savings_guaranteed=False,
        assumptions=assumptions,
        overlapping_finding_ids=overlapping_ids,
        notes=notes,
    )


def simulate_default_scenarios(
    context: RecommendationContext,
    *,
    conservative_factor: float,
    findings: list[RecommendationFinding] | None = None,
) -> list[WhatIfScenarioResult]:
    requests = [
        WhatIfScenarioRequest(
            scenario=WhatIfScenarioKind.MODEL_SUBSTITUTION, substitute_cost_factor=0.6
        ),
        WhatIfScenarioRequest(
            scenario=WhatIfScenarioKind.INPUT_TOKEN_REDUCTION, reduction_fraction=0.2
        ),
        WhatIfScenarioRequest(
            scenario=WhatIfScenarioKind.OUTPUT_TOKEN_REDUCTION, reduction_fraction=0.2
        ),
        WhatIfScenarioRequest(
            scenario=WhatIfScenarioKind.PROMPT_CACHING, cache_hit_rate=0.4
        ),
        WhatIfScenarioRequest(
            scenario=WhatIfScenarioKind.REDUCED_AGENT_INVOCATIONS, reduction_fraction=0.25
        ),
        WhatIfScenarioRequest(
            scenario=WhatIfScenarioKind.RAG_CONTEXT_REDUCTION, reduction_fraction=0.3
        ),
    ]
    return [
        simulate_scenario(
            req, context, conservative_factor=conservative_factor, findings=findings
        )
        for req in requests
    ]
