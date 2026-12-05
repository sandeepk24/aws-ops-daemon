"""Recommendation rule interfaces and deterministic YAML engine."""

from aws_ops_daemon.recommendations.base import Recommendation, RecommendationRule
from aws_ops_daemon.recommendations.engine import (
    RankedRecommendationReport,
    RecommendationEngineService,
    RecommendationFinding,
)
from aws_ops_daemon.recommendations.registry import build_recommendation_registry

__all__ = [
    "RankedRecommendationReport",
    "Recommendation",
    "RecommendationEngineService",
    "RecommendationFinding",
    "RecommendationRule",
    "build_recommendation_registry",
]
