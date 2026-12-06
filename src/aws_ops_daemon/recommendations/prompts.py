"""Prompt analytics recommendation rules."""

from __future__ import annotations

from aws_ops_daemon.analytics.base import AnalyticsResult
from aws_ops_daemon.recommendations.base import Recommendation, RecommendationRule, RecommendationSeverity


class PromptAnalyticsRecommendationRule(RecommendationRule):
    lens = "prompt_analytics"

    def evaluate(self, result: AnalyticsResult) -> list[Recommendation]:
        recommendations: list[Recommendation] = []

        expensive = result.metrics.get("expensive_prompt_findings", 0.0)
        if expensive > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Expensive prompt templates detected",
                    summary=(
                        f"{int(expensive)} prompt template/fingerprint group(s) rank highly by "
                        "estimated spend or token proxy. Review system prompts and history growth."
                    ),
                    severity=RecommendationSeverity.HIGH,
                )
            )

        duplicates = result.metrics.get("duplicate_findings", 0.0)
        if duplicates > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Repeated prompts or duplicate requests found",
                    summary=(
                        f"{int(duplicates)} keyed-HMAC duplicate/prefix finding(s) suggest cacheable "
                        "static prefixes or redundant identical requests."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )

        bloat = result.metrics.get("context_bloat_findings", 0.0)
        if bloat > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Context bloat in tools, outputs, or RAG context",
                    summary=(
                        f"{int(bloat)} invocation(s) exceed configured thresholds for tools, "
                        "tool results, output tokens, or identifiable RAG context."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )

        unattributed = result.metrics.get("unattributed_estimated_cost_records", 0.0)
        if unattributed > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Unattributed estimated invocation costs",
                    summary=(
                        f"{int(unattributed)} record(s) lack verified estimated USD. "
                        "Token proxies are used for ranking; prices are never invented."
                    ),
                    severity=RecommendationSeverity.LOW,
                )
            )

        missing_logs = result.metrics.get("sources_missing_logs", 0.0)
        if result.metrics.get("records_parsed", 0.0) == 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="No invocation logs parsed",
                    summary=(
                        "Configure CloudWatch log groups and/or approved S3 destinations, and ensure "
                        "Bedrock model invocation logging is enabled."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )
        elif missing_logs > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Some invocation-log sources returned no data",
                    summary=f"{int(missing_logs)} configured source(s) had missing logs in the window.",
                    severity=RecommendationSeverity.LOW,
                )
            )

        if result.metrics.get("persist_raw_content", 0.0) == 1.0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Raw content persistence is enabled",
                    summary=(
                        "prompts.persist_raw_content=true stores redacted previews. Keep disabled "
                        "unless required and access-controlled."
                    ),
                    severity=RecommendationSeverity.HIGH,
                )
            )

        expensive_apps = result.metrics.get("expensive_application_findings", 0.0)
        if expensive_apps > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="High-spend applications ranked from invocation logs",
                    summary=(
                        f"{int(expensive_apps)} application(s) rank highly by estimated spend or "
                        "token proxy. Review templates and session amplification."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )

        optimizations = result.metrics.get("optimization_recommendations", 0.0)
        if optimizations > 0:
            savings = result.metrics.get("projected_token_savings_high", 0.0)
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Deterministic prompt optimization opportunities",
                    summary=(
                        f"{int(optimizations)} optimization recommendation(s) with projected high "
                        f"token savings of ~{int(savings)} (not guaranteed; no LLM used)."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )

        return recommendations
