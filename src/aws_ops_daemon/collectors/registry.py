"""Collector registry for lens domains."""

from aws_ops_daemon.collectors.agentops import AgentOpsCollector
from aws_ops_daemon.collectors.base import Collector
from aws_ops_daemon.collectors.bedrock_finops import BedrockFinOpsCollector
from aws_ops_daemon.collectors.latency import LatencyAnalysisCollector
from aws_ops_daemon.collectors.prompts import PromptAnalyticsCollector
from aws_ops_daemon.collectors.rag import RagOptimizationCollector
from aws_ops_daemon.collectors.storage_opt import StorageOptimizationCollector
from aws_ops_daemon.config.models import AppConfig


def build_collector_registry(config: AppConfig | None = None) -> dict[str, Collector]:
    """Build the collector registry."""
    return {
        "bedrock_finops": BedrockFinOpsCollector(config=config),
        "agentops": AgentOpsCollector(config=config),
        "prompt_analytics": PromptAnalyticsCollector(config=config),
        "rag_optimization": RagOptimizationCollector(config=config),
        "latency_analysis": LatencyAnalysisCollector(config=config),
        "storage_optimization": StorageOptimizationCollector(config=config),
    }
