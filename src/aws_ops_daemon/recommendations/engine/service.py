"""Orchestrate ruleset load, evaluation, allocation, ranking, and what-if simulation."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from aws_ops_daemon.config.models import RecommendationEngineSettings
from aws_ops_daemon.recommendations.engine.allocator import allocate_savings
from aws_ops_daemon.recommendations.engine.evaluator import evaluate_ruleset
from aws_ops_daemon.recommendations.engine.loader import load_ruleset
from aws_ops_daemon.recommendations.engine.models import (
    RankedRecommendationReport,
    WhatIfScenarioRequest,
    WhatIfScenarioResult,
)
from aws_ops_daemon.recommendations.engine.ranking import rank_findings
from aws_ops_daemon.recommendations.engine.schema import (
    RecommendationContext,
    RecommendationRuleset,
)
from aws_ops_daemon.recommendations.engine.simulator import (
    simulate_default_scenarios,
    simulate_scenario,
)
from aws_ops_daemon.schemas.common import MissingDataState


class RecommendationEngineService:
    """Deterministic YAML recommendation engine (no AWS mutations, no auto-apply)."""

    def __init__(
        self,
        settings: RecommendationEngineSettings | None = None,
        ruleset: RecommendationRuleset | None = None,
        ruleset_path: Path | None = None,
    ) -> None:
        self.settings = settings or RecommendationEngineSettings()
        if ruleset is not None:
            self.ruleset = ruleset
        else:
            path = ruleset_path or self.settings.ruleset_path
            self.ruleset = load_ruleset(path)
        if (
            self.settings.ruleset_version is not None
            and self.ruleset.version != self.settings.ruleset_version
        ):
            raise ValueError(
                f"ruleset version {self.ruleset.version!r} does not match configured "
                f"ruleset_version {self.settings.ruleset_version!r}"
            )

    @property
    def conservative_factor(self) -> float:
        # Settings override ruleset default when provided via AppConfig.
        return self.settings.conservative_factor

    def evaluate(
        self,
        context: RecommendationContext,
        *,
        include_what_if: bool = True,
        what_if_requests: list[WhatIfScenarioRequest] | None = None,
    ) -> RankedRecommendationReport:
        if not self.settings.enabled:
            return RankedRecommendationReport(
                report_id=str(uuid4()),
                ruleset_id=self.ruleset.ruleset_id,
                ruleset_version=self.ruleset.version,
                state=MissingDataState.MISSING,
                findings=[],
                what_if_results=[],
                double_counting_prevented=self.settings.prevent_double_counting,
                auto_applied=False,
                summary="Recommendation engine disabled in configuration.",
                notes=["Engine disabled; no findings generated."],
            )

        # Ensure environment default.
        if context.environment is None:
            context = context.model_copy(
                update={"environment": self.settings.default_environment}
            )

        raw_findings = evaluate_ruleset(
            self.ruleset,
            context,
            conservative_factor=self.conservative_factor,
        )
        allocated, raw_total, allocated_total = allocate_savings(
            raw_findings,
            self.ruleset,
            prevent_double_counting=self.settings.prevent_double_counting,
        )
        ranked = rank_findings(allocated)

        what_if: list[WhatIfScenarioResult] = []
        if include_what_if:
            if what_if_requests:
                what_if = [
                    simulate_scenario(
                        req,
                        context,
                        conservative_factor=self.conservative_factor,
                        findings=ranked,
                    )
                    for req in what_if_requests
                ]
            else:
                what_if = simulate_default_scenarios(
                    context,
                    conservative_factor=self.conservative_factor,
                    findings=ranked,
                )

        state = MissingDataState.AVAILABLE if ranked else MissingDataState.MISSING
        if context.metrics and not ranked:
            state = MissingDataState.PARTIAL

        summary = (
            f"{len(ranked)} finding(s) from ruleset {self.ruleset.ruleset_id} "
            f"v{self.ruleset.version}; allocated savings midpoint total "
            f"${allocated_total:.2f} (raw ${raw_total:.2f}). "
            "Savings are projected ranges only and are never auto-applied."
        )

        return RankedRecommendationReport(
            report_id=str(uuid4()),
            ruleset_id=self.ruleset.ruleset_id,
            ruleset_version=self.ruleset.version,
            state=state,
            findings=ranked,
            what_if_results=what_if,
            total_raw_projected_savings_usd=raw_total,
            total_allocated_savings_usd=allocated_total,
            double_counting_prevented=self.settings.prevent_double_counting,
            auto_applied=False,
            metrics={
                "finding_count": float(len(ranked)),
                "what_if_count": float(len(what_if)),
                "raw_projected_savings_usd": raw_total,
                "allocated_savings_usd": allocated_total,
                "conservative_factor": self.conservative_factor,
            },
            summary=summary,
            notes=[
                "Never claim guaranteed savings.",
                "Never automatically apply remediations.",
            ],
        )
