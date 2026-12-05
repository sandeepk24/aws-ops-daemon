"""Collector registry for lens domains."""

from aws_ops_daemon.collectors.agentops import AgentOpsCollector
from aws_ops_daemon.collectors.base import Collector
from aws_ops_daemon.collectors.bedrock_finops import BedrockFinOpsCollector
from aws_ops_daemon.collectors.latency import LatencyAnalysisCollector
from aws_ops_daemon.collectors.prompts import PromptAnalyticsCollector
from aws_ops_daemon.collectors.rag import RagOptimizationCollector


def build_collector_registry() -> dict[str, Collector]:
    """Build the static collector registry.

    The returned objects are stubs only and must not be treated as implemented collectors.
    """
    return {
        "bedrock_finops": BedrockFinOpsCollector(),
        "agentops": AgentOpsCollector(),
        "prompt_analytics": PromptAnalyticsCollector(),
        "rag_optimization": RagOptimizationCollector(),
        "latency_analysis": LatencyAnalysisCollector(),
    }
