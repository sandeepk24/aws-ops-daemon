"""Storage optimization collector for AI-linked S3 and vector backends."""

from __future__ import annotations

from aws_ops_daemon.collectors.base import Collector, CollectorRunRequest
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState
from aws_ops_daemon.storage_opt.service import StorageOptimizationService


class StorageOptimizationCollector(Collector):
    domain_name = "storage_optimization"

    def __init__(
        self,
        config: AppConfig | None = None,
        service: StorageOptimizationService | None = None,
    ) -> None:
        self._config = config
        self._service = service

    def collect(self, request: CollectorRunRequest) -> MissingDataEnvelope:
        if request.dry_run:
            return MissingDataEnvelope(
                state=MissingDataState.MISSING,
                reason="dry-run: storage optimization collector did not call AWS APIs",
            )
        if self._service is None:
            if self._config is None:
                return MissingDataEnvelope(
                    state=MissingDataState.ERROR,
                    reason="StorageOptimizationCollector requires AppConfig or service",
                )
            self._service = StorageOptimizationService(config=self._config)
        snapshot = self._service.analyze(persist=True)
        return MissingDataEnvelope(state=snapshot.state, reason=snapshot.summary)
