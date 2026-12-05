"""Assumed-role credential material with explicit expiration metadata."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any


@dataclass(frozen=True)
class AssumedRoleCredentials:
    """Temporary credentials returned by STS AssumeRole."""

    access_key_id: str
    secret_access_key: str
    session_token: str
    expiration: datetime
    assumed_role_arn: str | None = None
    account_id: str | None = None

    @classmethod
    def from_assume_role_response(cls, response: dict[str, Any]) -> "AssumedRoleCredentials":
        credentials = response["Credentials"]
        expiration = credentials["Expiration"]
        if expiration.tzinfo is None:
            expiration = expiration.replace(tzinfo=UTC)
        assumed = response.get("AssumedRoleUser", {})
        return cls(
            access_key_id=credentials["AccessKeyId"],
            secret_access_key=credentials["SecretAccessKey"],
            session_token=credentials["SessionToken"],
            expiration=expiration,
            assumed_role_arn=assumed.get("Arn"),
        )

    def expires_within(self, skew: timedelta) -> bool:
        """Return True when credentials should be refreshed."""
        return datetime.now(UTC) >= (self.expiration - skew)
