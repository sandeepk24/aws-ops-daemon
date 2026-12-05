"""Common typed schemas used across the platform."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class MissingDataState(StrEnum):
    """Explicit data availability state."""

    AVAILABLE = "AVAILABLE"
    MISSING = "MISSING"
    PARTIAL = "PARTIAL"
    ERROR = "ERROR"


class MissingDataEnvelope(BaseModel):
    """Standard envelope for communicating data availability and provenance."""

    model_config = ConfigDict(extra="forbid")

    state: MissingDataState
    reason: str | None = None
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def is_usable(self) -> bool:
        """Return whether the payload can be used for downstream analytics."""
        return self.state in {MissingDataState.AVAILABLE, MissingDataState.PARTIAL}
