"""Recommendation rule for the AgentOps lens."""

from __future__ import annotations

from aws_ops_daemon.analytics.base import AnalyticsResult
from aws_ops_daemon.recommendations.base import Recommendation, RecommendationRule, RecommendationSeverity


class AgentOpsRecommendationRule(RecommendationRule):
    lens = "agentops"

    def evaluate(self, result: AnalyticsResult) -> list[Recommendation]:
        recommendations: list[Recommendation] = []
        incomplete = result.metrics.get("incomplete_traces", 0.0)
        findings = result.metrics.get("findings", 0.0)
        fabricated = result.metrics.get("fabricated_steps", 0.0)
        rec_count = result.metrics.get("recommendation_count", 0.0)

        if fabricated > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Fabricated agent steps detected (unexpected)",
                    summary="AgentOps must never invent missing execution steps; investigate pipeline.",
                    severity=RecommendationSeverity.HIGH,
                )
            )
        if incomplete > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Incomplete agent traces observed",
                    summary=(
                        f"{int(incomplete)} incomplete trace(s). Improve OTel/X-Ray coverage; "
                        "do not infer missing steps."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )
        if findings > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Agent execution anti-patterns found",
                    summary=(
                        f"{int(findings)} finding(s) across loops, retries, tool repetition, "
                        "or token-consuming failures."
                    ),
                    severity=RecommendationSeverity.HIGH,
                )
            )
        if rec_count > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Detailed AgentOps recommendations available in snapshot",
                    summary=(
                        f"{int(rec_count)} snapshot recommendation(s) cover deterministic workflows, "
                        "bounded iterations, selective tools, parallelism, and state compression."
                    ),
                    severity=RecommendationSeverity.LOW,
                )
            )
        if not recommendations:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="No high-severity AgentOps issues detected from metrics",
                    summary=result.summary or "AgentOps completed without threshold breaches.",
                    severity=RecommendationSeverity.LOW,
                )
            )
        return recommendations
