"""Bedrock FinOps analytics engine."""

from __future__ import annotations

from aws_ops_daemon.analytics.base import AnalyticsEngine, AnalyticsRequest, AnalyticsResult
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.finops.repository import FinOpsRepository
from aws_ops_daemon.finops.service import BedrockFinOpsService
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState


class BedrockFinOpsAnalyticsEngine(AnalyticsEngine):
    """Analyze Bedrock cost datasets and expose FinOps metrics."""

    lens = "bedrock_finops"

    def __init__(self, config: AppConfig | None = None, service: BedrockFinOpsService | None = None) -> None:
        self._config = config
        self._service = service

    def analyze(self, request: AnalyticsRequest) -> AnalyticsResult:
        if request.dataset.state == MissingDataState.MISSING and "dry-run" in (request.dataset.reason or ""):
            return AnalyticsResult(
                lens=self.lens,
                summary="Skipped FinOps analytics because collector ran in dry-run mode.",
                metrics={},
                data_state=request.dataset,
            )

        if self._service is None:
            if self._config is None:
                return AnalyticsResult(
                    lens=self.lens,
                    summary="FinOps analytics engine is not configured with AppConfig/service.",
                    metrics={},
                    data_state=MissingDataEnvelope(
                        state=MissingDataState.ERROR,
                        reason="missing FinOps service configuration",
                    ),
                )
            self._service = BedrockFinOpsService(config=self._config)

        # Prefer an already persisted snapshot when metadata provides an id.
        snapshot_id = request.metadata.get("snapshot_id")
        if snapshot_id and self._config is not None:
            loaded = FinOpsRepository(self._config.storage.sqlite_path).get_snapshot(str(snapshot_id))
            if loaded is not None:
                return AnalyticsResult(
                    lens=self.lens,
                    summary=loaded.summary,
                    metrics=loaded.metrics,
                    data_state=MissingDataEnvelope(state=loaded.state, reason=loaded.summary),
                )

        successful_requests = request.metadata.get("successful_requests")
        provisioned_utilization = request.metadata.get("provisioned_utilization")
        snapshot = self._service.analyze(
            persist=True,
            successful_requests=float(successful_requests) if successful_requests is not None else None,
            provisioned_utilization=provisioned_utilization
            if isinstance(provisioned_utilization, dict)
            else None,
        )
        return AnalyticsResult(
            lens=self.lens,
            summary=snapshot.summary,
            metrics=snapshot.metrics,
            data_state=MissingDataEnvelope(state=snapshot.state, reason=snapshot.summary),
        )
