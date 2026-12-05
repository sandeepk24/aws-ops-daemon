"""Recommendation rule contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.analytics.base import AnalyticsResult


class RecommendationSeverity(StrEnum):
    """Severity levels for recommendations."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class Recommendation(BaseModel):
    """A normalized recommendation output."""

    model_config = ConfigDict(extra="forbid")

    lens: str
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    severity: RecommendationSeverity = RecommendationSeverity.LOW


class RecommendationRule(ABC):
    """Rule contract for converting analytics into operator guidance."""

    lens: str

    @abstractmethod
    def evaluate(self, result: AnalyticsResult) -> list[Recommendation]:
        """Return zero or more recommendations for an analytics result."""


class StubRecommendationRule(RecommendationRule):
    """Recommendation stub that preserves the contract until rules are authored."""

    def __init__(self, lens: str) -> None:
        self.lens = lens

    def evaluate(self, result: AnalyticsResult) -> list[Recommendation]:
        raise NotImplementedError(
            f"{self.lens} recommendation rules are scaffold stubs only; no evaluation logic is implemented"
        )
