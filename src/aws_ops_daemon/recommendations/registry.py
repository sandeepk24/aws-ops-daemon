"""Recommendation registry."""

from aws_ops_daemon.recommendations.agentops import AgentOpsRecommendationRule
from aws_ops_daemon.recommendations.base import RecommendationRule
from aws_ops_daemon.recommendations.bedrock_finops import BedrockFinOpsRecommendationRule
from aws_ops_daemon.recommendations.latency import LatencyAnalysisRecommendationRule
from aws_ops_daemon.recommendations.prompts import PromptAnalyticsRecommendationRule
from aws_ops_daemon.recommendations.rag import RagOptimizationRecommendationRule
from aws_ops_daemon.recommendations.storage_opt import StorageOptimizationRecommendationRule


def build_recommendation_registry() -> dict[str, RecommendationRule]:
    """Build the recommendation rule registry."""
    return {
        "bedrock_finops": BedrockFinOpsRecommendationRule(),
        "agentops": AgentOpsRecommendationRule(),
        "prompt_analytics": PromptAnalyticsRecommendationRule(),
        "rag_optimization": RagOptimizationRecommendationRule(),
        "latency_analysis": LatencyAnalysisRecommendationRule(),
        "storage_optimization": StorageOptimizationRecommendationRule(),
    }
