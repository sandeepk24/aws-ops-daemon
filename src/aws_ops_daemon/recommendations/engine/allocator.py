"""Allocate projected savings without double-counting overlapping findings."""

from __future__ import annotations

from aws_ops_daemon.recommendations.engine.models import RecommendationFinding
from aws_ops_daemon.recommendations.engine.schema import RecommendationRuleset


def _midpoint(finding: RecommendationFinding) -> float:
    low = finding.projected_savings_usd_low or 0.0
    high = finding.projected_savings_usd_high or 0.0
    return (low + high) / 2.0


def allocate_savings(
    findings: list[RecommendationFinding],
    ruleset: RecommendationRuleset,
    *,
    prevent_double_counting: bool = True,
) -> tuple[list[RecommendationFinding], float, float]:
    """Return findings with allocated_savings_usd set.

    When prevent_double_counting is true, findings that share an exclusivity group
    share a group budget derived from the max current cost in the group times the
    configured group_budget_fraction (further limiting overlapping claims).
    """
    if not findings:
        return [], 0.0, 0.0

    raw_total = sum(_midpoint(f) for f in findings)
    if not prevent_double_counting:
        updated: list[RecommendationFinding] = []
        for finding in findings:
            mid = _midpoint(finding)
            updated.append(finding.model_copy(update={"allocated_savings_usd": mid}))
        return updated, raw_total, raw_total

    # Index rule -> groups from ruleset (authoritative) plus finding.savings_groups.
    rule_groups: dict[str, list[str]] = {
        rule.id: list(rule.savings_groups) for rule in ruleset.rules
    }
    for finding in findings:
        if finding.rule_id not in rule_groups:
            rule_groups[finding.rule_id] = list(finding.savings_groups)

    # Group -> findings in that exclusivity set.
    groups_present: dict[str, list[RecommendationFinding]] = {}
    ungrouped: list[RecommendationFinding] = []
    for finding in findings:
        groups = rule_groups.get(finding.rule_id) or finding.savings_groups
        if not groups:
            ungrouped.append(finding)
            continue
        for group in groups:
            groups_present.setdefault(group, []).append(finding)

    allocated: dict[str, float] = {f.finding_id: 0.0 for f in findings}
    claimed_in_group: dict[str, set[str]] = {}

    for group, members in groups_present.items():
        # Unique by finding_id while preserving order.
        unique: list[RecommendationFinding] = []
        seen: set[str] = set()
        for member in members:
            if member.finding_id in seen:
                continue
            seen.add(member.finding_id)
            unique.append(member)

        budget_fraction = ruleset.group_budget_fractions.get(group, 0.35)
        baseline = max((m.current_estimated_cost_usd or 0.0) for m in unique)
        budget = baseline * budget_fraction * ruleset.conservative_factor

        # Prefer higher midpoint first within the group.
        ordered = sorted(unique, key=_midpoint, reverse=True)
        remaining = budget
        for member in ordered:
            claim = min(_midpoint(member), remaining)
            # A finding in multiple groups keeps the max claim across groups
            # but never more than its own midpoint.
            allocated[member.finding_id] = max(allocated[member.finding_id], claim)
            remaining = max(0.0, remaining - claim)
            claimed_in_group.setdefault(group, set()).add(member.finding_id)

    for finding in ungrouped:
        allocated[finding.finding_id] = _midpoint(finding)

    # Cap each finding at its own projected midpoint.
    updated_findings: list[RecommendationFinding] = []
    for finding in findings:
        mid = _midpoint(finding)
        value = min(allocated.get(finding.finding_id, 0.0), mid)
        notes = list(finding.notes)
        if finding.savings_groups and value < mid - 1e-9:
            notes.append(
                "Allocated savings reduced to prevent double-counting within "
                f"exclusivity group(s): {', '.join(finding.savings_groups)}."
            )
        updated_findings.append(
            finding.model_copy(update={"allocated_savings_usd": value, "notes": notes})
        )

    allocated_total = sum(f.allocated_savings_usd or 0.0 for f in updated_findings)
    return updated_findings, raw_total, allocated_total
