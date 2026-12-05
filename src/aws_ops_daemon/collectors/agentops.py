"""AgentOps collector backed by AgentCore observability, OTel, and logs."""

from __future__ import annotations

from aws_ops_daemon.agentops.service import AgentOpsService
from aws_ops_daemon.collectors.base import Collector, CollectorRunRequest
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState


class AgentOpsCollector(Collector):
    """Collect agent execution telemetry and reconstruct graphs.

    Never fabricates missing spans. Never invokes agent runtimes.
    """

    domain_name = "agentops"

    def __init__(
        self,
        config: AppConfig | None = None,
        service: AgentOpsService | None = None,
    ) -> None:
        self._config = config
        self._service = service

    def collect(self, request: CollectorRunRequest) -> MissingDataEnvelope:
        if request.dry_run:
            return MissingDataEnvelope(
                state=MissingDataState.MISSING,
                reason="dry-run: agentops collector did not call AWS APIs",
            )
        if self._service is None:
            if self._config is None:
                return MissingDataEnvelope(
                    state=MissingDataState.ERROR,
                    reason="AgentOpsCollector requires AppConfig or AgentOpsService",
                )
            self._service = AgentOpsService(config=self._config)
        snapshot = self._service.analyze(persist=True)
        return MissingDataEnvelope(state=snapshot.state, reason=snapshot.summary)
