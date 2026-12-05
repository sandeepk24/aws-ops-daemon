"""Analytics registry."""

from aws_ops_daemon.analytics.base import AnalyticsEngine, StubAnalyticsEngine


def build_analytics_registry() -> dict[str, AnalyticsEngine]:
    """Build the analytics engine registry with explicit stubs."""
    return {
        "bedrock_finops": StubAnalyticsEngine("bedrock_finops"),
        "agentops": StubAnalyticsEngine("agentops"),
        "prompt_analytics": StubAnalyticsEngine("prompt_analytics"),
        "rag_optimization": StubAnalyticsEngine("rag_optimization"),
        "latency_analysis": StubAnalyticsEngine("latency_analysis"),
    }
