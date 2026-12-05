"""Latency analysis recommendation rules."""

from __future__ import annotations

from aws_ops_daemon.analytics.base import AnalyticsResult
from aws_ops_daemon.recommendations.base import Recommendation, RecommendationRule, RecommendationSeverity


class LatencyAnalysisRecommendationRule(RecommendationRule):
    lens = "latency_analysis"

    def evaluate(self, result: AnalyticsResult) -> list[Recommendation]:
        recommendations: list[Recommendation] = []

        high_latency = result.metrics.get("high_latency_grains", 0.0)
        if high_latency > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="High model latency grains detected",
                    summary=(
                        f"{int(high_latency)} grain(s) exceed the configured P95 latency threshold. "
                        "Inspect model choice, prompt/output size, and throttle correlation findings."
                    ),
                    severity=RecommendationSeverity.HIGH,
                )
            )

        bottlenecks = result.metrics.get("bottleneck_findings", 0.0)
        if bottlenecks > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Latency bottleneck findings available",
                    summary=(
                        f"{int(bottlenecks)} bottleneck finding(s) include model- and application-level "
                        "evidence from CloudWatch metrics and optional span breakdowns."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )

        if result.metrics.get("global_latency_p95_available", 1.0) == 0.0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Global P95 latency intentionally withheld",
                    summary=(
                        "Cross-series global percentiles are not computed by averaging per-model "
                        "percentiles. Use per-grain window percentiles or an undimensioned series."
                    ),
                    severity=RecommendationSeverity.LOW,
                )
            )

        skipped = result.metrics.get("metric_queries_issued")
        discovered = result.metrics.get("discovered_metrics", 0.0)
        if discovered == 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="No CloudWatch AI metrics discovered",
                    summary=(
                        "ListMetrics returned no Bedrock/AgentCore/Knowledge Base metrics for the "
                        "configured namespaces. Confirm invocations exist and IAM allows cloudwatch:ListMetrics."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )
        elif skipped is not None and skipped == 0 and discovered > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Metrics discovered but no datapoints queried",
                    summary="Review query budgets and collection window settings in latency config.",
                    severity=RecommendationSeverity.LOW,
                )
            )

        return recommendations
