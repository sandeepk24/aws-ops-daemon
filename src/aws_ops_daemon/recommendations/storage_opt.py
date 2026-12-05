"""Recommendation rule for the storage optimization lens."""

from __future__ import annotations

from aws_ops_daemon.analytics.base import AnalyticsResult
from aws_ops_daemon.recommendations.base import Recommendation, RecommendationRule, RecommendationSeverity


class StorageOptimizationRecommendationRule(RecommendationRule):
    lens = "storage_optimization"

    def evaluate(self, result: AnalyticsResult) -> list[Recommendation]:
        recommendations: list[Recommendation] = []
        duplicates = result.metrics.get("duplicate_groups", 0.0)
        overlaps = result.metrics.get("overlap_findings", 0.0)
        multipart = result.metrics.get("incomplete_multipart_total", 0.0)
        rec_count = result.metrics.get("recommendation_count", 0.0)

        if duplicates > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Potential duplicate AI documents detected",
                    summary=(
                        f"{int(duplicates)} duplicate group(s) found from checksums/metadata. "
                        "Do not delete on ETag-only matches; validate dependencies first."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )
        if overlaps > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Overlapping Knowledge Base datasets",
                    summary=(
                        f"{int(overlaps)} overlap finding(s) suggest shared S3 prefixes or vector backends."
                    ),
                    severity=RecommendationSeverity.MEDIUM,
                )
            )
        if multipart >= 10:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Incomplete multipart uploads accumulating",
                    summary=(
                        f"incomplete_multipart_total={int(multipart)}. "
                        "Add abort-incomplete-multipart lifecycle rules."
                    ),
                    severity=RecommendationSeverity.LOW,
                )
            )
        if rec_count > 0:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="Detailed storage recommendations available in snapshot",
                    summary=(
                        f"{int(rec_count)} snapshot recommendation(s) cover lifecycle, dedupe, "
                        "retention, consolidation, and right-sizing with dependency checks."
                    ),
                    severity=RecommendationSeverity.LOW,
                )
            )
        if not recommendations:
            recommendations.append(
                Recommendation(
                    lens=self.lens,
                    title="No high-severity storage issues detected from metrics",
                    summary=result.summary or "Storage optimization completed without threshold breaches.",
                    severity=RecommendationSeverity.LOW,
                )
            )
        return recommendations
