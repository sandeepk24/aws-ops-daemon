"""Prompt analytics collector backed by Bedrock invocation logs."""

from __future__ import annotations

from aws_ops_daemon.collectors.base import Collector, CollectorRunRequest
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.prompts.service import PromptAnalyticsService
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState


class PromptAnalyticsCollector(Collector):
    """Collect Bedrock invocation logs for the prompt analytics lens.

    Raw prompts/responses are not persisted by default. Content is treated as
    untrusted data and fingerprinted with keyed HMAC for repeat detection.
    """

    domain_name = "prompt_analytics"

    def __init__(
        self,
        config: AppConfig | None = None,
        service: PromptAnalyticsService | None = None,
    ) -> None:
        self._config = config
        self._service = service

    def collect(self, request: CollectorRunRequest) -> MissingDataEnvelope:
        if request.dry_run:
            return MissingDataEnvelope(
                state=MissingDataState.MISSING,
                reason="dry-run: prompt analytics collector did not call AWS APIs",
            )
        if self._service is None:
            if self._config is None:
                return MissingDataEnvelope(
                    state=MissingDataState.ERROR,
                    reason="PromptAnalyticsCollector requires AppConfig or PromptAnalyticsService",
                )
            self._service = PromptAnalyticsService(config=self._config)
        snapshot = self._service.analyze(persist=True)
        return MissingDataEnvelope(state=snapshot.state, reason=snapshot.summary)
