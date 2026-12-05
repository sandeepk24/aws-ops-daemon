"""Prompt analytics collector stub."""

from aws_ops_daemon.collectors.base import StubCollector


class PromptAnalyticsCollector(StubCollector):
    """Future home for prompt analytics collection."""

    def __init__(self) -> None:
        super().__init__(domain_name="prompt_analytics")
