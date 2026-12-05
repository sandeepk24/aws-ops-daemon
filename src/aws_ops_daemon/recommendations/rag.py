"""Recommendation rule for the RAG optimization lens."""

from __future__ import annotations

from aws_ops_daemon.analytics.base import AnalyticsResult
from aws_ops_daemon.recommendations.base import Recommendation, RecommendationRule, RecommendationSeverity


class RagOptimizationRecommendationRule(RecommendationRule):
    lens = "rag_optimization"

    def evaluate(self, result: AnalyticsResult) -> list[Recommendation]:
        recommendations: list[Recommendation] = []
        empty_rate = result.metrics.get("avg_empty_result_rate", 0.0)
        failure_rate = result.metrics.get("avg_retrieval_failure_rate", 0.0)
        modified = result.metrics.get("total_documents_modified", 0.0)
        rec_count = result.metrics.get("recommendation_count", 0.0)

        if empty_rate >= 0.15:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Elevated empty retrieval result rate",
                    summary=(
                        f"Passive telemetry avg_empty_result_rate={empty_rate:.3f}. "
                        "Review metadata filters, hybrid search, and corpus coverage."
                    ),
                    severity=RecommendationSeverity.HIGH,
                )
            )
        if failure_rate >= 0.05:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Retrieval failures above threshold",
                    summary=(
                        f"avg_retrieval_failure_rate={failure_rate:.3f}. "
                        "Investigate Knowledge Base invocation errors and throttles."
                    ),
                    severity=RecommendationSeverity.HIGH,
                )
            )
        if modified >= 10:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="High document modification / re-embedding volume",
                    summary=(
                        f"total_documents_modified={int(modified)}. "
                        "Reduce ingestion churn before attributing embedding cost."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )
        if rec_count > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Detailed RAG recommendations available in snapshot",
                    summary=(
                        f"{int(rec_count)} snapshot recommendation(s) cover chunking, Top-K, "
                        "hybrid search, reranking, and context budgeting with migration/validation steps."
                    ),
                    severity=RecommendationSeverity.LOW,
                )
            )
        if not recommendations:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="No high-severity RAG issues detected from metrics",
                    summary=result.summary or "RAG analytics completed without threshold breaches.",
                    severity=RecommendationSeverity.LOW,
                )
            )
        return recommendations
