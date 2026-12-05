"""Bedrock FinOps recommendation rules."""

from __future__ import annotations

from aws_ops_daemon.analytics.base import AnalyticsResult
from aws_ops_daemon.recommendations.base import Recommendation, RecommendationRule, RecommendationSeverity


class BedrockFinOpsRecommendationRule(RecommendationRule):
    lens = "bedrock_finops"

    def evaluate(self, result: AnalyticsResult) -> list[Recommendation]:
        recommendations: list[Recommendation] = []
        growth = result.metrics.get("historical_slope_usd_per_day")
        if growth is not None and growth > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Bedrock cost trend is rising",
                    summary=(
                        f"Historical daily spend slope is ${growth:.2f}/day. "
                        "Review inference profiles, provisioned throughput, and top models."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )

        for key, amount in result.metrics.items():
            if key.startswith("actual_category_provisioned_throughput") and amount > 0:
                recommendations.append(
                    Recommendation(
                        lens=self.lens,
                        title="Review provisioned throughput utilization",
                        summary=(
                            f"Provisioned throughput actual spend is ${amount:.2f}. "
                            "Investigate idle capacity anomalies before renewing commitments."
                        ),
                        severity=RecommendationSeverity.HIGH,
                    )
                )
                break

        cps = result.metrics.get("cost_per_successful_request_usd")
        if cps is not None and cps == cps and cps > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Track cost per successful request",
                    summary=f"Current cost per successful request is ${cps:.6f}.",
                    severity=RecommendationSeverity.LOW,
                )
            )

        missing_rates = result.metrics.get("pricing_missing_rates", 0.0)
        if missing_rates > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Verified pricing gaps detected",
                    summary=(
                        f"{int(missing_rates)} pricing catalog rows are MISSING. "
                        "Estimated costs were withheld rather than invented."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )
        return recommendations
