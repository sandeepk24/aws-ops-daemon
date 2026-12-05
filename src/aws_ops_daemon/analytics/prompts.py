"""Prompt analytics engine over invocation-log snapshots."""

from __future__ import annotations

from aws_ops_daemon.analytics.base import AnalyticsEngine, AnalyticsRequest, AnalyticsResult
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.prompts.repository import PromptAnalyticsRepository
from aws_ops_daemon.prompts.service import PromptAnalyticsService
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState


class PromptAnalyticsEngine(AnalyticsEngine):
    lens = "prompt_analytics"

    def __init__(
        self,
        config: AppConfig | None = None,
        service: PromptAnalyticsService | None = None,
    ) -> None:
        self._config = config
        self._service = service

    def analyze(self, request: AnalyticsRequest) -> AnalyticsResult:
        if request.dataset.state == MissingDataState.MISSING and "dry-run" in (request.dataset.reason or ""):
            return AnalyticsResult(
                lens=self.lens,
                summary="Skipped prompt analytics because collector ran in dry-run mode.",
                metrics={},
                data_state=request.dataset,
            )
        if self._service is None:
            if self._config is None:
                return AnalyticsResult(
                    lens=self.lens,
                    summary="Prompt analytics engine is not configured with AppConfig/service.",
                    metrics={},
                    data_state=MissingDataEnvelope(
                        state=MissingDataState.ERROR,
                        reason="missing prompt analytics service configuration",
                    ),
                )
            self._service = PromptAnalyticsService(config=self._config)

        snapshot_id = request.metadata.get("snapshot_id")
        if snapshot_id and self._config is not None:
            loaded = PromptAnalyticsRepository(self._config.storage.sqlite_path).get_snapshot(
                str(snapshot_id)
            )
            if loaded is not None:
                return AnalyticsResult(
                    lens=self.lens,
                    summary=loaded.summary,
                    metrics=loaded.metrics,
                    data_state=MissingDataEnvelope(state=loaded.state, reason=loaded.summary),
                )

        snapshot = self._service.analyze(persist=True)
        return AnalyticsResult(
            lens=self.lens,
            summary=snapshot.summary,
            metrics=snapshot.metrics,
            data_state=MissingDataEnvelope(state=snapshot.state, reason=snapshot.summary),
        )
