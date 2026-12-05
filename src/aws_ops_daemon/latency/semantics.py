"""Map discovered CloudWatch metric names to normalized semantics."""

from __future__ import annotations

from aws_ops_daemon.latency.models import MetricNamespaceFamily, MetricSemantic

_SEMANTIC_ALIASES: dict[str, MetricSemantic] = {
    "invocations": MetricSemantic.INVOCATIONS,
    "knowledgebaseinvocations": MetricSemantic.INVOCATIONS,
    "inputtokencount": MetricSemantic.INPUT_TOKENS,
    "outputtokencount": MetricSemantic.OUTPUT_TOKENS,
    "cachereadinputtokencount": MetricSemantic.CACHE_READ_TOKENS,
    "cachereadtokencount": MetricSemantic.CACHE_READ_TOKENS,
    "cachewriteinputtokencount": MetricSemantic.CACHE_WRITE_TOKENS,
    "cachewritetokencount": MetricSemantic.CACHE_WRITE_TOKENS,
    "invocationlatency": MetricSemantic.INVOCATION_LATENCY,
    "modellatency": MetricSemantic.INVOCATION_LATENCY,
    "modelinvocationtotaltime": MetricSemantic.INVOCATION_LATENCY,
    "timetofirsttoken": MetricSemantic.TIME_TO_FIRST_TOKEN,
    "invocationtimetofirstbyte": MetricSemantic.TIME_TO_FIRST_TOKEN,
    "invocationthrottles": MetricSemantic.THROTTLES,
    "modelinvocationthrottles": MetricSemantic.THROTTLES,
    "invocationclienterrors": MetricSemantic.CLIENT_ERRORS,
    "modelinvocationclienterrors": MetricSemantic.CLIENT_ERRORS,
    "invocationservererrors": MetricSemantic.SERVER_ERRORS,
    "modelinvocationservererrors": MetricSemantic.SERVER_ERRORS,
    "invocationquotautilization": MetricSemantic.QUOTA_UTILIZATION,
    "gettokenusage": MetricSemantic.QUOTA_UTILIZATION,
    "concurrentinvocations": MetricSemantic.CONCURRENT_INVOCATIONS,
    "retrievallatency": MetricSemantic.RETRIEVAL_LATENCY,
}


def classify_namespace(namespace: str) -> MetricNamespaceFamily:
    lowered = namespace.lower()
    if "knowledge" in lowered:
        return MetricNamespaceFamily.KNOWLEDGE_BASE
    if "agentcore" in lowered:
        return MetricNamespaceFamily.AGENTCORE
    if "bedrock" in lowered:
        return MetricNamespaceFamily.BEDROCK
    return MetricNamespaceFamily.OTHER


def classify_metric_name(metric_name: str) -> MetricSemantic:
    key = "".join(ch for ch in metric_name.lower() if ch.isalnum())
    return _SEMANTIC_ALIASES.get(key, MetricSemantic.OTHER)


def is_latency_metric(semantic: MetricSemantic) -> bool:
    return semantic in {
        MetricSemantic.INVOCATION_LATENCY,
        MetricSemantic.TIME_TO_FIRST_TOKEN,
        MetricSemantic.RETRIEVAL_LATENCY,
    }
