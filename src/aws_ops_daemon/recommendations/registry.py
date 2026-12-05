"""Recommendation registry."""

from aws_ops_daemon.recommendations.base import RecommendationRule, StubRecommendationRule
from aws_ops_daemon.recommendations.bedrock_finops import BedrockFinOpsRecommendationRule
from aws_ops_daemon.recommendations.latency import LatencyAnalysisRecommendationRule
from aws_ops_daemon.recommendations.prompts import PromptAnalyticsRecommendationRule


def build_recommendation_registry() -> dict[str, RecommendationRule]:
    """Build the recommendation rule registry."""
    return {
        "bedrock_finops": BedrockFinOpsRecommendationRule(),
        "agentops": StubRecommendationRule("agentops"),
        "prompt_analytics": PromptAnalyticsRecommendationRule(),
        "rag_optimization": StubRecommendationRule("rag_optimization"),
        "latency_analysis": LatencyAnalysisRecommendationRule(),
    }
