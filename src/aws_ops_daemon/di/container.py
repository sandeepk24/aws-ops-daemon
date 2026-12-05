"""Application dependency container."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from aws_ops_daemon.aws.session import AwsSessionFactory
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.logging import configure_logging


@dataclass
class ApplicationContainer:
    """Simple typed dependency container for application services."""

    config: AppConfig
    session_factory: AwsSessionFactory = field(default_factory=AwsSessionFactory)

    def configure(self) -> None:
        """Initialize cross-cutting runtime concerns."""
        configure_logging(self.config.app.log_level.value)

    @property
    def logger(self) -> logging.Logger:
        """Return the application logger."""
        return logging.getLogger("aws_ops_daemon")
