"""Deterministic evaluation of YAML recommendation rules against a context."""

from __future__ import annotations

from aws_ops_daemon.recommendations.engine.models import RecommendationFinding
from aws_ops_daemon.recommendations.engine.schema import (
    MetricPredicate,
    RecommendationContext,
    RecommendationRuleDefinition,
    RecommendationRuleset,
)


def _compare(predicate: MetricPredicate, metrics: dict[str, float]) -> bool:
    if predicate.op == "exists":
        return predicate.metric in metrics
    if predicate.metric not in metrics:
        return False
    observed = metrics[predicate.metric]
    assert predicate.value is not None
    if predicate.op == "gt":
        return observed > predicate.value
    if predicate.op == "gte":
        return observed >= predicate.value
    if predicate.op == "lt":
        return observed < predicate.value
    if predicate.op == "lte":
        return observed <= predicate.value
    if predicate.op == "eq":
        return observed == predicate.value
    return False


def rule_matches(rule: RecommendationRuleDefinition, context: RecommendationContext) -> bool:
    if not rule.enabled:
        return False
    if rule.when_all and not all(_compare(p, context.metrics) for p in rule.when_all):
        return False
    if rule.when_any and not any(_compare(p, context.metrics) for p in rule.when_any):
        return False
    if not rule.when_all and not rule.when_any:
        return False
    return True


def _projected_savings(
    rule: RecommendationRuleDefinition,
    context: RecommendationContext,
    conservative_factor: float,
) -> tuple[float | None, float | None, float | None]:
    cost_metric = rule.savings.cost_metric
    current_cost = context.metrics.get(cost_metric)
    if current_cost is None:
        current_cost = rule.savings.fallback_cost_usd
    if current_cost is None or current_cost < 0:
        return None, None, None
    low = current_cost * rule.savings.savings_fraction_low * conservative_factor
    high = current_cost * rule.savings.savings_fraction_high * conservative_factor
    return current_cost, low, high


def _calculation_method(rule: RecommendationRuleDefinition, conservative_factor: float) -> str:
    return (
        f"{rule.calculation_method}; "
        f"cost_metric={rule.savings.cost_metric}; "
        f"fraction=[{rule.savings.savings_fraction_low}, {rule.savings.savings_fraction_high}]; "
        f"conservative_factor={conservative_factor}"
    )


def build_finding(
    rule: RecommendationRuleDefinition,
    ruleset: RecommendationRuleset,
    context: RecommendationContext,
    *,
    conservative_factor: float,
) -> RecommendationFinding | None:
    current_cost, low, high = _projected_savings(rule, context, conservative_factor)
    evidence: dict[str, float | str] = {}
    for key in rule.evidence_metrics:
        if key in context.metrics:
            evidence[key] = context.metrics[key]
        elif key in context.labels:
            evidence[key] = context.labels[key]

    if rule.require_measurable_evidence and not evidence:
        # Refuse unsupported conclusions without measurable evidence.
        return None
    if current_cost is None:
        return None

    period = None
    if rule.measurement_period_key in context.labels:
        period = context.labels[rule.measurement_period_key]
    elif context.measurement_period:
        period = context.measurement_period

    affected = None
    if rule.resource_metric_label and rule.resource_metric_label in context.labels:
        affected = context.labels[rule.resource_metric_label]
    if affected is None:
        affected = "unattributed-resource"

    application = context.labels.get(rule.application_label_key) or context.labels.get(
        "top_application"
    )
    model = context.labels.get(rule.model_label_key) or context.labels.get("top_model")

    account = context.account_id
    if rule.account_metric and rule.account_metric in context.labels:
        account = context.labels[rule.account_metric]

    code_changes = list(rule.code_or_config_changes)
    if not code_changes:
        # Fall back to remediation steps that look like concrete config/code actions.
        code_changes = [
            step
            for step in rule.remediation_steps
            if any(
                token in step.lower()
                for token in (
                    "config",
                    "yaml",
                    "json",
                    "sdk",
                    "api",
                    "client",
                    "template",
                    "max_tokens",
                    "numberofresults",
                    "requestmetadata",
                    "cache",
                    "model_id",
                    "inference",
                )
            )
        ]

    return RecommendationFinding(
        finding_id=f"{ruleset.ruleset_id}:{ruleset.version}:{rule.id}",
        rule_id=rule.id,
        ruleset_version=ruleset.version,
        severity=rule.severity,
        title=rule.title,
        account_id=account,
        environment=context.environment,
        affected_resource=affected,
        affected_application=application,
        affected_model=model,
        lens=rule.lens,
        observed_evidence=evidence,
        measurement_period=period or "unspecified-period",
        calculation_method=_calculation_method(rule, conservative_factor),
        root_cause_hypothesis=rule.root_cause_hypothesis.strip(),
        current_estimated_cost_usd=current_cost,
        projected_savings_usd_low=low,
        projected_savings_usd_high=high,
        allocated_savings_usd=None,
        savings_guaranteed=False,
        unsupported_conclusion=False,
        confidence=rule.confidence,
        implementation_effort=rule.implementation_effort,
        operational_risk=rule.operational_risk,
        latency_impact=rule.latency_impact,
        quality_risks=list(rule.quality_risks),
        security_risks=list(rule.security_risks),
        remediation_steps=list(rule.remediation_steps),
        code_or_config_changes=code_changes,
        validation_plan=list(rule.validation_plan),
        rollback_plan=list(rule.rollback_plan),
        savings_groups=list(rule.savings_groups),
        notes=[
            "Projected savings are conservative ranges, not guarantees.",
            "Remediations are never applied automatically by this engine.",
            "Finding includes measurable evidence, affected resource/application/model, "
            "period, calculation method, and validation steps.",
        ],
    )


def evaluate_ruleset(
    ruleset: RecommendationRuleset,
    context: RecommendationContext,
    *,
    conservative_factor: float | None = None,
) -> list[RecommendationFinding]:
    factor = conservative_factor if conservative_factor is not None else ruleset.conservative_factor
    findings: list[RecommendationFinding] = []
    for rule in ruleset.rules:
        if rule_matches(rule, context):
            finding = build_finding(rule, ruleset, context, conservative_factor=factor)
            if finding is not None:
                findings.append(finding)
    return findings
