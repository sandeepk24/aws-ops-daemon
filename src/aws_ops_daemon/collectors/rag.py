"""RAG optimization collector stub."""

from aws_ops_daemon.collectors.base import StubCollector


class RagOptimizationCollector(StubCollector):
    """Future home for retrieval and context-quality collection."""

    def __init__(self) -> None:
        super().__init__(domain_name="rag_optimization")
