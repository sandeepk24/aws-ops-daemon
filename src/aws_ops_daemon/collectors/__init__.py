"""Collector contracts and stub registry."""

from aws_ops_daemon.collectors.base import CollectionWindow, Collector, CollectorRunRequest
from aws_ops_daemon.collectors.registry import build_collector_registry

__all__ = ["CollectionWindow", "Collector", "CollectorRunRequest", "build_collector_registry"]
