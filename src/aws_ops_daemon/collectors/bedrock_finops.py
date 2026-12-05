"""Bedrock FinOps collector stub."""

from aws_ops_daemon.collectors.base import StubCollector


class BedrockFinOpsCollector(StubCollector):
    """Future home for Bedrock cost and utilization collection."""

    def __init__(self) -> None:
        super().__init__(domain_name="bedrock_finops")
