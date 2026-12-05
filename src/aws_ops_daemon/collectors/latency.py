"""Latency analysis collector stub."""

from aws_ops_daemon.collectors.base import StubCollector


class LatencyAnalysisCollector(StubCollector):
    """Future home for request and system latency collection."""

    def __init__(self) -> None:
        super().__init__(domain_name="latency_analysis")
