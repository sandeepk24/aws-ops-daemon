"""Recommendation registry."""

from aws_ops_daemon.recommendations.base import RecommendationRule, StubRecommendationRule


def build_recommendation_registry() -> dict[str, RecommendationRule]:
    """Build the recommendation rule registry with explicit stubs."""
    return {
        "bedrock_finops": StubRecommendationRule("bedrock_finops"),
        "agentops": StubRecommendationRule("agentops"),
        "prompt_analytics": StubRecommendationRule("prompt_analytics"),
        "rag_optimization": StubRecommendationRule("rag_optimization"),
        "latency_analysis": StubRecommendationRule("latency_analysis"),
    }
