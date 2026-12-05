"""Latency analysis collector backed by CloudWatch metrics (and optional X-Ray)."""

from __future__ import annotations

from aws_ops_daemon.collectors.base import Collector, CollectorRunRequest
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.latency.service import LatencyAnalysisService
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState


class LatencyAnalysisCollector(Collector):
    """Collect CloudWatch performance metrics for the latency analysis lens.

    Discovery is evidence-based (ListMetrics). The collector never assumes every
    model publishes identical telemetry and never mutates AWS resources.
    """

    domain_name = "latency_analysis"

    def __init__(
        self,
        config: AppConfig | None = None,
        service: LatencyAnalysisService | None = None,
    ) -> None:
        self._config = config
        self._service = service

    def collect(self, request: CollectorRunRequest) -> MissingDataEnvelope:
        if request.dry_run:
            return MissingDataEnvelope(
                state=MissingDataState.MISSING,
                reason="dry-run: latency analysis collector did not call AWS APIs",
            )
        if self._service is None:
            if self._config is None:
                return MissingDataEnvelope(
                    state=MissingDataState.ERROR,
                    reason="LatencyAnalysisCollector requires AppConfig or LatencyAnalysisService",
                )
            self._service = LatencyAnalysisService(config=self._config)
        snapshot = self._service.analyze(persist=True)
        return MissingDataEnvelope(
            state=snapshot.state,
            reason=snapshot.summary,
        )
