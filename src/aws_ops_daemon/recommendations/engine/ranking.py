"""Rank recommendation findings by impact, confidence, effort, and risk."""

from __future__ import annotations

from aws_ops_daemon.recommendations.engine.models import (
    ConfidenceLevel,
    ImplementationEffort,
    OperationalRisk,
    RecommendationFinding,
)

_CONFIDENCE_WEIGHT = {
    ConfidenceLevel.HIGH: 1.0,
    ConfidenceLevel.MEDIUM: 0.75,
    ConfidenceLevel.LOW: 0.5,
}

_EFFORT_PENALTY = {
    ImplementationEffort.LOW: 0.0,
    ImplementationEffort.MEDIUM: 0.15,
    ImplementationEffort.HIGH: 0.35,
}

_RISK_PENALTY = {
    OperationalRisk.LOW: 0.0,
    OperationalRisk.MEDIUM: 0.15,
    OperationalRisk.HIGH: 0.35,
}


def score_finding(finding: RecommendationFinding) -> float:
    """Higher is better. Uses allocated savings when present."""
    impact = finding.allocated_savings_usd
    if impact is None:
        low = finding.projected_savings_usd_low or 0.0
        high = finding.projected_savings_usd_high or 0.0
        impact = (low + high) / 2.0
    confidence = _CONFIDENCE_WEIGHT[finding.confidence]
    effort_penalty = _EFFORT_PENALTY[finding.implementation_effort]
    risk_penalty = _RISK_PENALTY[finding.operational_risk]
    return impact * confidence * (1.0 - effort_penalty) * (1.0 - risk_penalty)


def rank_findings(findings: list[RecommendationFinding]) -> list[RecommendationFinding]:
    scored = [
        finding.model_copy(update={"rank_score": score_finding(finding)}) for finding in findings
    ]
    return sorted(
        scored,
        key=lambda f: (
            -(f.rank_score or 0.0),
            -(f.allocated_savings_usd or 0.0),
            f.rule_id,
        ),
    )
