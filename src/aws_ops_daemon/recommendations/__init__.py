"""Recommendation rule interfaces."""

from aws_ops_daemon.recommendations.base import Recommendation, RecommendationRule
from aws_ops_daemon.recommendations.registry import build_recommendation_registry

__all__ = ["Recommendation", "RecommendationRule", "build_recommendation_registry"]
