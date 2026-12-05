"""Read-only AWS client factory with adaptive retries and credential refresh."""

from __future__ import annotations

import logging
import threading
from datetime import timedelta
from typing import Any

import boto3
from botocore.config import Config as BotocoreConfig
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
)

from aws_ops_daemon.aws.credentials import AssumedRoleCredentials
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.inventory.api_catalog import assert_operation_allowed
from aws_ops_daemon.inventory.models import InventoryError, RegionalAvailability

LOGGER = logging.getLogger("aws_ops_daemon.inventory.clients")


class ReadOnlyClientProxy:
    """Proxy that only permits approved read operations from the API catalog."""

    def __init__(self, client: Any, service_name: str) -> None:
        self._client = client
        self._service_name = service_name

    def __getattr__(self, item: str) -> Any:
        if item.startswith("_"):
            return getattr(self._client, item)
        # boto3 public methods are snake_case; map to OperationName for allowlist checks.
        operation_name = _snake_to_operation(item)
        if hasattr(self._client, item) and callable(getattr(self._client, item)):
            assert_operation_allowed(self._service_name, operation_name)

            def _guarded(*args: Any, **kwargs: Any) -> Any:
                return getattr(self._client, item)(*args, **kwargs)

            return _guarded
        return getattr(self._client, item)

    @property
    def meta(self) -> Any:
        return self._client.meta

    def can_paginate(self, operation_name: str) -> bool:
        return self._client.can_paginate(operation_name)

    def get_paginator(self, operation_name: str) -> Any:
        assert_operation_allowed(self._service_name, operation_name)
        return self._client.get_paginator(operation_name)


class RefreshableTargetSession:
    """Session holder that refreshes STS credentials before expiry."""

    def __init__(
        self,
        target: SessionTarget,
        session_factory: AwsSessionFactory,
        *,
        refresh_skew: timedelta = timedelta(minutes=5),
    ) -> None:
        self._target = target
        self._session_factory = session_factory
        self._refresh_skew = refresh_skew
        self._lock = threading.RLock()
        self._credentials: AssumedRoleCredentials | None = None
        self._session: boto3.session.Session | None = None

    @property
    def target(self) -> SessionTarget:
        return self._target

    def get_session(self) -> boto3.session.Session:
        with self._lock:
            if self._session is None or self._credentials is None or self._credentials.expires_within(
                self._refresh_skew
            ):
                self._session, self._credentials = self._session_factory.create_target_session_with_metadata(
                    self._target
                )
                LOGGER.info(
                    "refreshed assumed-role credentials",
                    extra={
                        "account": self._target.account.name,
                        "region": self._target.region,
                        "expiration": self._credentials.expiration.isoformat(),
                    },
                )
            return self._session

    def client(self, service_name: str) -> ReadOnlyClientProxy:
        session = self.get_session()
        raw = session.client(service_name, config=_adaptive_config())
        return ReadOnlyClientProxy(raw, service_name)


def _adaptive_config() -> BotocoreConfig:
    return BotocoreConfig(
        retries={"max_attempts": 8, "mode": "adaptive"},
        read_timeout=60,
        connect_timeout=10,
        user_agent_extra="aws-ops-daemon-inventory/0.1.0",
    )


def classify_regional_error(exc: Exception) -> tuple[RegionalAvailability, InventoryError]:
    """Map AWS/client exceptions into regional availability + inventory error."""
    retryable = isinstance(exc, (EndpointConnectionError, ConnectTimeoutError, ReadTimeoutError))
    if isinstance(exc, EndpointConnectionError):
        return (
            RegionalAvailability.UNAVAILABLE,
            InventoryError(
                scope="region",
                error_type=type(exc).__name__,
                message=str(exc),
                retryable=True,
            ),
        )
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code", "ClientError")
        message = exc.response.get("Error", {}).get("Message", str(exc))
        operation = exc.operation_name if hasattr(exc, "operation_name") else None
        if code in {"UnrecognizedClientException", "InvalidClientTokenId"}:
            availability = RegionalAvailability.UNAVAILABLE
        elif code in {"AccessDeniedException", "AccessDenied", "UnauthorizedOperation"}:
            availability = RegionalAvailability.ACCESS_DENIED
        elif code in {
            "ExpiredTokenException",
            "RequestExpired",
            "PriorRequestNotComplete",
            "ThrottlingException",
            "TooManyRequestsException",
            "ServiceUnavailableException",
        }:
            availability = RegionalAvailability.UNKNOWN
            retryable = True
        else:
            availability = RegionalAvailability.UNKNOWN
        return (
            availability,
            InventoryError(
                scope="api",
                operation=operation,
                error_type=code,
                message=message,
                retryable=retryable,
            ),
        )
    if isinstance(exc, BotoCoreError):
        return (
            RegionalAvailability.UNKNOWN,
            InventoryError(
                scope="botocore",
                error_type=type(exc).__name__,
                message=str(exc),
                retryable=retryable,
            ),
        )
    return (
        RegionalAvailability.UNKNOWN,
        InventoryError(
            scope="runtime",
            error_type=type(exc).__name__,
            message=str(exc),
            retryable=False,
        ),
    )


def _snake_to_operation(method_name: str) -> str:
    return "".join(part.capitalize() for part in method_name.split("_"))
