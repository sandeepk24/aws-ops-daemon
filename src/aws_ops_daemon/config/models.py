"""Typed configuration models for aws-ops-daemon."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FORBIDDEN_STATIC_CREDENTIAL_KEYS = {
    "aws_access_key_id",
    "aws_secret_access_key",
    "aws_session_token",
    "access_key_id",
    "secret_access_key",
    "session_token",
}


class DeploymentEnvironment(StrEnum):
    """Supported application environments."""

    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    """Supported application log levels."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class AppSettings(BaseModel):
    """General application settings."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    env: DeploymentEnvironment = DeploymentEnvironment.DEVELOPMENT
    log_level: LogLevel = LogLevel.INFO
    read_only: bool = True
    allow_llm_invocations: bool = False

    @model_validator(mode="after")
    def validate_safety_relationship(self) -> "AppSettings":
        if self.allow_llm_invocations and self.read_only:
            return self
        if self.allow_llm_invocations and not self.read_only:
            return self
        return self


class StorageSettings(BaseModel):
    """Storage configuration."""

    model_config = ConfigDict(extra="forbid")

    sqlite_path: Path


class AwsAccountConfig(BaseModel):
    """An AWS account target resolved via the host credential chain plus STS."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    account_id: str = Field(pattern=r"^\d{12}$")
    role_arn: str = Field(pattern=r"^arn:aws(-[a-z]+)?:iam::\d{12}:role\/[\w+=,.@\-_/]+$")
    external_id: str | None = None
    regions: list[str] = Field(min_length=1)
    enabled: bool = True

    @field_validator("regions")
    @classmethod
    def validate_regions(cls, value: list[str]) -> list[str]:
        normalized = [region.strip() for region in value if region.strip()]
        if not normalized:
            msg = "at least one non-empty AWS region is required"
            raise ValueError(msg)
        return normalized


class AwsCollectionSettings(BaseModel):
    """Incremental collection defaults."""

    model_config = ConfigDict(extra="forbid")

    incremental: bool = True
    default_lookback_hours: int = Field(default=24, ge=1, le=24 * 30)
    max_parallel_accounts: int = Field(default=2, ge=1, le=32)
    max_parallel_regions: int = Field(default=2, ge=1, le=64)


class AwsSettings(BaseModel):
    """AWS topology and collection behavior."""

    model_config = ConfigDict(extra="forbid")

    default_region: str = Field(min_length=1)
    accounts: list[AwsAccountConfig] = Field(default_factory=list)
    collection: AwsCollectionSettings = Field(default_factory=AwsCollectionSettings)

    @model_validator(mode="after")
    def require_enabled_account(self) -> "AwsSettings":
        if not any(account.enabled for account in self.accounts):
            msg = "at least one AWS account must be enabled"
            raise ValueError(msg)
        return self


class FeatureFlags(BaseModel):
    """Feature flags for lens domains."""

    model_config = ConfigDict(extra="forbid")

    bedrock_finops: bool = True
    agentops: bool = True
    prompt_analytics: bool = True
    rag_optimization: bool = True
    latency_analysis: bool = True


class ApiSettings(BaseModel):
    """HTTP server settings."""

    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = Field(default=8080, ge=1, le=65535)


class AppConfig(BaseModel):
    """Top-level application configuration."""

    model_config = ConfigDict(extra="forbid")

    app: AppSettings
    storage: StorageSettings
    aws: AwsSettings
    features: FeatureFlags = Field(default_factory=FeatureFlags)
    api: ApiSettings = Field(default_factory=ApiSettings)

    @classmethod
    def validate_raw_config(cls, raw_config: dict[str, Any]) -> "AppConfig":
        """Validate a config mapping after enforcing repository-level security rules."""
        _assert_no_static_credentials(raw_config)
        return cls.model_validate(raw_config)


def _assert_no_static_credentials(value: Any, path: tuple[str, ...] = ()) -> None:
    """Reject any config tree containing static credential keys."""
    if isinstance(value, dict):
        for key, nested_value in value.items():
            normalized_key = key.lower()
            current_path = (*path, key)
            if normalized_key in FORBIDDEN_STATIC_CREDENTIAL_KEYS:
                joined_path = ".".join(current_path)
                msg = f"static AWS credentials are not allowed in config: {joined_path}"
                raise ValueError(msg)
            _assert_no_static_credentials(nested_value, current_path)
        return
    if isinstance(value, list):
        for index, nested_value in enumerate(value):
            _assert_no_static_credentials(nested_value, (*path, str(index)))
