"""CloudWatch metrics collection and model performance (latency) analytics."""

from aws_ops_daemon.latency.models import LatencySnapshot
from aws_ops_daemon.latency.service import LatencyAnalysisService

__all__ = ["LatencyAnalysisService", "LatencySnapshot"]
