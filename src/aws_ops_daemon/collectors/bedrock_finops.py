"""Bedrock FinOps collector backed by Cost Explorer / CUR / Pricing."""

from __future__ import annotations

from aws_ops_daemon.collectors.base import Collector, CollectorRunRequest
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.finops.service import BedrockFinOpsService
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState


class BedrockFinOpsCollector(Collector):
    """Collect Bedrock cost evidence for the FinOps lens.

    The collector itself does not mutate AWS resources. It delegates to
    ``BedrockFinOpsService`` which reads Cost Explorer, optional CUR Athena
    datasets, and the AWS Price List API.
    """

    domain_name = "bedrock_finops"

    def __init__(self, config: AppConfig | None = None, service: BedrockFinOpsService | None = None) -> None:
        self._config = config
        self._service = service

    def collect(self, request: CollectorRunRequest) -> MissingDataEnvelope:
        if request.dry_run:
            return MissingDataEnvelope(
                state=MissingDataState.MISSING,
                reason="dry-run: Bedrock FinOps collector did not call AWS APIs",
            )
        if self._service is None:
            if self._config is None:
                return MissingDataEnvelope(
                    state=MissingDataState.ERROR,
                    reason="BedrockFinOpsCollector requires AppConfig or BedrockFinOpsService",
                )
            self._service = BedrockFinOpsService(config=self._config)
        snapshot = self._service.analyze(persist=True)
        return MissingDataEnvelope(
            state=snapshot.state,
            reason=snapshot.summary,
        )
