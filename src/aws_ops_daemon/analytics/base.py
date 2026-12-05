"""Analytics engine contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.schemas.common import MissingDataEnvelope


class AnalyticsRequest(BaseModel):
    """Inputs for analytics execution."""

    model_config = ConfigDict(extra="forbid")

    lens: str = Field(min_length=1)
    dataset: MissingDataEnvelope
    metadata: dict[str, Any] = Field(default_factory=dict)


class AnalyticsResult(BaseModel):
    """Normalized analytics result shape."""

    model_config = ConfigDict(extra="forbid")

    lens: str
    summary: str
    metrics: dict[str, float] = Field(default_factory=dict)
    data_state: MissingDataEnvelope


class AnalyticsEngine(ABC):
    """Base class for analytics engines."""

    lens: str

    @abstractmethod
    def analyze(self, request: AnalyticsRequest) -> AnalyticsResult:
        """Analyze normalized source data for one lens."""


class StubAnalyticsEngine(AnalyticsEngine):
    """Analytics stub that protects the module boundary until implementations exist."""

    def __init__(self, lens: str) -> None:
        self.lens = lens

    def analyze(self, request: AnalyticsRequest) -> AnalyticsResult:
        raise NotImplementedError(
            f"{self.lens} analytics is a scaffold stub only; no analytical transformations are implemented"
        )
