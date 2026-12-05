"""AWS session factory built on the host credential chain and STS AssumeRole."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import boto3
from botocore.config import Config as BotocoreConfig

from aws_ops_daemon.config.models import AwsAccountConfig


@dataclass(frozen=True)
class SessionTarget:
    """Resolved account and region target for a session."""

    account: AwsAccountConfig
    region: str


class AwsSessionFactory:
    """Create boto3 sessions using the ambient credential chain and STS AssumeRole."""

    def __init__(self, user_agent_extra: str = "aws-ops-daemon/0.1.0") -> None:
        self._user_agent_extra = user_agent_extra

    def create_target_session(self, target: SessionTarget) -> boto3.session.Session:
        """Create a boto3 session for a target account and region."""
        base_session = boto3.Session(region_name=target.region)
        sts_client = base_session.client("sts", config=self._botocore_config())

        assume_role_kwargs: dict[str, Any] = {
            "RoleArn": target.account.role_arn,
            "RoleSessionName": self._role_session_name(target),
        }
        if target.account.external_id:
            assume_role_kwargs["ExternalId"] = target.account.external_id

        response = sts_client.assume_role(**assume_role_kwargs)
        credentials = response["Credentials"]
        return boto3.Session(
            aws_access_key_id=credentials["AccessKeyId"],
            aws_secret_access_key=credentials["SecretAccessKey"],
            aws_session_token=credentials["SessionToken"],
            region_name=target.region,
        )

    def _botocore_config(self) -> BotocoreConfig:
        return BotocoreConfig(
            retries={"max_attempts": 5, "mode": "standard"},
            user_agent_extra=self._user_agent_extra,
        )

    def _role_session_name(self, target: SessionTarget) -> str:
        slug = target.account.name.replace(" ", "-")
        return f"aws-ops-daemon-{slug}-{target.region}"
