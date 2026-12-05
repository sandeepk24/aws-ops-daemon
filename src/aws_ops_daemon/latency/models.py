"""Typed CloudWatch performance and latency analytics models."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.schemas.common import MissingDataState


class MetricNamespaceFamily(StrEnum):
    """Logical family for discovered CloudWatch namespaces."""

    BEDROCK = "bedrock"
    AGENTCORE = "agentcore"
    KNOWLEDGE_BASE = "knowledge_base"
    OTHER = "other"
    UNKNOWN = "unknown"


class LatencyComponent(StrEnum):
    """Latency contribution categories derived from metrics or spans."""

    MODEL = "model"
    RETRIEVAL = "retrieval"
    TOOL = "tool"
    ORCHESTRATION = "orchestration"
    APPLICATION = "application"
    END_TO_END = "end_to_end"
    UNKNOWN = "unknown"


class MetricSemantic(StrEnum):
    """Normalized semantic meaning of a discovered CloudWatch metric name."""

    INVOCATIONS = "invocations"
    INPUT_TOKENS = "input_tokens"
    OUTPUT_TOKENS = "output_tokens"
    CACHE_READ_TOKENS = "cache_read_tokens"
    CACHE_WRITE_TOKENS = "cache_write_tokens"
    INVOCATION_LATENCY = "invocation_latency"
    TIME_TO_FIRST_TOKEN = "time_to_first_token"
    THROTTLES = "throttles"
    CLIENT_ERRORS = "client_errors"
    SERVER_ERRORS = "server_errors"
    QUOTA_UTILIZATION = "quota_utilization"
    CONCURRENT_INVOCATIONS = "concurrent_invocations"
    RETRIEVAL_LATENCY = "retrieval_latency"
    OTHER = "other"


class DiscoveredMetric(BaseModel):
    """One CloudWatch metric identity discovered via ListMetrics."""

    model_config = ConfigDict(extra="forbid")

    namespace: str
    namespace_family: MetricNamespaceFamily
    metric_name: str
    semantic: MetricSemantic
    dimensions: dict[str, str] = Field(default_factory=dict)
    account_id: str
    region: str


class MetricDatapoint(BaseModel):
    """A single CloudWatch datapoint for a discovered metric identity."""

    model_config = ConfigDict(extra="forbid")

    metric: DiscoveredMetric
    timestamp: datetime
    statistic: str
    value: float
    unit: str | None = None
    sample_count: float | None = None


class MetricSeriesSummary(BaseModel):
    """Aggregated CloudWatch statistics for one metric identity over a window.

    Percentile fields are only populated from a single CloudWatch ExtendedStatistics
    query for that series. Callers must never average series percentiles to invent a
    cross-series global percentile.
    """

    model_config = ConfigDict(extra="forbid")

    metric: DiscoveredMetric
    window_start: datetime
    window_end: datetime
    sum_value: float | None = None
    average_value: float | None = None
    sample_count: float | None = None
    maximum_value: float | None = None
    p50: float | None = None
    p95: float | None = None
    p99: float | None = None
    percentile_source: str | None = None
    datapoint_count: int = 0
    status: MissingDataState = MissingDataState.AVAILABLE
    notes: str | None = None


class PerformanceRates(BaseModel):
    """Throughput / error / throttle rates for one dimension grain."""

    model_config = ConfigDict(extra="forbid")

    grain_key: str
    account_id: str | None = None
    region: str | None = None
    model_id: str | None = None
    application: str | None = None
    namespace_family: MetricNamespaceFamily = MetricNamespaceFamily.UNKNOWN
    invocations: float | None = None
    throughput_per_second: float | None = None
    error_rate: float | None = None
    throttle_rate: float | None = None
    client_errors: float | None = None
    server_errors: float | None = None
    throttles: float | None = None
    input_tokens: float | None = None
    output_tokens: float | None = None
    cache_read_tokens: float | None = None
    cache_write_tokens: float | None = None
    quota_utilization: float | None = None
    latency_p50_ms: float | None = None
    latency_p95_ms: float | None = None
    latency_p99_ms: float | None = None
    ttft_p50_ms: float | None = None
    ttft_p95_ms: float | None = None
    ttft_p99_ms: float | None = None
    output_tokens_per_second: float | None = None
    output_tokens_per_second_status: MissingDataState = MissingDataState.MISSING
    status: MissingDataState = MissingDataState.AVAILABLE
    evidence: dict[str, Any] = Field(default_factory=dict)


class CorrelationFinding(BaseModel):
    """Correlation between latency and a driver dimension."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str
    driver: str
    method: str
    coefficient: float | None = None
    sample_size: int
    interpretation: str
    status: MissingDataState
    evidence: dict[str, Any] = Field(default_factory=dict)


class SpanLatencyBreakdown(BaseModel):
    """Latency contribution by component from trace/span evidence."""

    model_config = ConfigDict(extra="forbid")

    grain_key: str
    application: str | None = None
    model_id: str | None = None
    total_ms: float | None = None
    model_ms: float | None = None
    retrieval_ms: float | None = None
    tool_ms: float | None = None
    orchestration_ms: float | None = None
    application_ms: float | None = None
    unknown_ms: float | None = None
    span_count: int = 0
    status: MissingDataState = MissingDataState.MISSING
    evidence: dict[str, Any] = Field(default_factory=dict)


class LatencyBottleneckFinding(BaseModel):
    """Model-level or application-level latency bottleneck with evidence."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str
    scope: str  # model | application
    subject: str
    component: LatencyComponent
    severity: str
    message: str
    latency_ms: float | None = None
    share_of_total: float | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)


class QueryCostReport(BaseModel):
    """Controls and accounting for CloudWatch query spend/risk."""

    model_config = ConfigDict(extra="forbid")

    window_start: datetime
    window_end: datetime
    incremental: bool
    namespaces_probed: list[str] = Field(default_factory=list)
    metrics_discovered: int = 0
    metric_queries_issued: int = 0
    metric_queries_skipped_budget: int = 0
    datapoints_returned: int = 0
    datapoints_truncated: bool = False
    list_metrics_calls: int = 0
    get_metric_data_calls: int = 0
    xray_calls: int = 0
    notes: list[str] = Field(default_factory=list)


class TraceSpanRecord(BaseModel):
    """Normalized span used to classify latency components."""

    model_config = ConfigDict(extra="forbid")

    span_id: str
    trace_id: str
    name: str
    component: LatencyComponent
    start_time: datetime
    duration_ms: float
    account_id: str | None = None
    region: str | None = None
    model_id: str | None = None
    application: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class LatencySnapshot(BaseModel):
    """Timestamped latency / model-performance analytics snapshot."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    state: MissingDataState
    discovered_metrics: list[DiscoveredMetric] = Field(default_factory=list)
    series: list[MetricSeriesSummary] = Field(default_factory=list)
    rates: list[PerformanceRates] = Field(default_factory=list)
    correlations: list[CorrelationFinding] = Field(default_factory=list)
    span_breakdowns: list[SpanLatencyBreakdown] = Field(default_factory=list)
    bottlenecks: list[LatencyBottleneckFinding] = Field(default_factory=list)
    query_cost: QueryCostReport | None = None
    metrics: dict[str, float] = Field(default_factory=dict)
    summary: str = ""
    errors: list[str] = Field(default_factory=list)
