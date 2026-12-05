"""Collector interfaces for AWS AI Lens domains."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from aws_ops_daemon.aws.session import SessionTarget
from aws_ops_daemon.schemas.common import MissingDataEnvelope, MissingDataState


@dataclass(frozen=True)
class CollectionWindow:
    """Represents an incremental collection boundary."""

    start_time: datetime
    end_time: datetime

    @classmethod
    def from_lookback_hours(cls, lookback_hours: int) -> "CollectionWindow":
        end_time = datetime.now(UTC)
        return cls(start_time=end_time - timedelta(hours=lookback_hours), end_time=end_time)


@dataclass(frozen=True)
class CollectorRunRequest:
    """Collector execution inputs for one account-region target."""

    target: SessionTarget
    window: CollectionWindow
    dry_run: bool = True


class Collector(ABC):
    """Base class for a collector that acquires raw or normalized source data."""

    domain_name: str

    @abstractmethod
    def collect(self, request: CollectorRunRequest) -> MissingDataEnvelope:
        """Collect data for a target window.

        Implementations should perform read-only AWS API access only, normalize source
        records, and return explicit data availability states. This scaffold intentionally
        leaves collection logic unimplemented.
        """


class StubCollector(Collector):
    """Collector stub that documents the intended domain but performs no AWS calls."""

    def __init__(self, domain_name: str) -> None:
        self.domain_name = domain_name

    def collect(self, request: CollectorRunRequest) -> MissingDataEnvelope:
        raise NotImplementedError(
            f"{self.domain_name} collector is a scaffold stub only; no boto3 API calls are implemented "
            f"for account {request.target.account.name} in {request.target.region}"
        )


def unavailable_data(reason: str) -> MissingDataEnvelope:
    """Build an explicit missing-data response for unimplemented collectors."""
    return MissingDataEnvelope(state=MissingDataState.MISSING, reason=reason)
