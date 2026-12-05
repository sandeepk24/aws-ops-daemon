"""Analytics registry."""

from aws_ops_daemon.analytics.agentops import AgentOpsAnalyticsEngine
from aws_ops_daemon.analytics.base import AnalyticsEngine
from aws_ops_daemon.analytics.bedrock_finops import BedrockFinOpsAnalyticsEngine
from aws_ops_daemon.analytics.latency import LatencyAnalysisAnalyticsEngine
from aws_ops_daemon.analytics.prompts import PromptAnalyticsEngine
from aws_ops_daemon.analytics.rag import RagOptimizationAnalyticsEngine
from aws_ops_daemon.analytics.storage_opt import StorageOptimizationAnalyticsEngine
from aws_ops_daemon.config.models import AppConfig


def build_analytics_registry(config: AppConfig | None = None) -> dict[str, AnalyticsEngine]:
    """Build the analytics engine registry."""
    return {
        "bedrock_finops": BedrockFinOpsAnalyticsEngine(config=config),
        "agentops": AgentOpsAnalyticsEngine(config=config),
        "prompt_analytics": PromptAnalyticsEngine(config=config),
        "rag_optimization": RagOptimizationAnalyticsEngine(config=config),
        "latency_analysis": LatencyAnalysisAnalyticsEngine(config=config),
        "storage_optimization": StorageOptimizationAnalyticsEngine(config=config),
    }
