"""RAG optimization collector backed by Knowledge Base discovery and passive telemetry."""

from __future__ import annotations

from aws_ops_daemon.collectors.base import Collector, CollectorRunRequest
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.rag.service import RagAnalyticsService
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState


class RagOptimizationCollector(Collector):
    """Collect KB configuration and passive retrieval telemetry.

    Never starts ingestion or RetrieveAndGenerate.
    """

    domain_name = "rag_optimization"

    def __init__(
        self,
        config: AppConfig | None = None,
        service: RagAnalyticsService | None = None,
    ) -> None:
        self._config = config
        self._service = service

    def collect(self, request: CollectorRunRequest) -> MissingDataEnvelope:
        if request.dry_run:
            return MissingDataEnvelope(
                state=MissingDataState.MISSING,
                reason="dry-run: rag optimization collector did not call AWS APIs",
            )
        if self._service is None:
            if self._config is None:
                return MissingDataEnvelope(
                    state=MissingDataState.ERROR,
                    reason="RagOptimizationCollector requires AppConfig or RagAnalyticsService",
                )
            self._service = RagAnalyticsService(config=self._config)
        snapshot = self._service.analyze(persist=True)
        return MissingDataEnvelope(state=snapshot.state, reason=snapshot.summary)
