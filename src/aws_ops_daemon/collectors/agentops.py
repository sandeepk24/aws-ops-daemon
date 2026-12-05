"""AgentOps collector stub."""

from aws_ops_daemon.collectors.base import StubCollector


class AgentOpsCollector(StubCollector):
    """Future home for agent execution and tool-use collection."""

    def __init__(self) -> None:
        super().__init__(domain_name="agentops")
