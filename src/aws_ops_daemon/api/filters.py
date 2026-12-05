"""Global dashboard filters and pagination query models."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class GlobalFilters(BaseModel):
    """Cross-page filters for account, region, environment, application, model, user, dates."""

    model_config = ConfigDict(extra="forbid")

    account_id: str | None = Field(default=None, pattern=r"^(\d{12})?$")
    region: str | None = Field(default=None, max_length=32)
    environment: str | None = Field(default=None, max_length=64)
    application: str | None = Field(default=None, max_length=128)
    model: str | None = Field(default=None, max_length=256)
    user_fingerprint: str | None = Field(default=None, max_length=128)
    start_date: date | None = None
    end_date: date | None = None
    # When true, force labeled synthetic demo payload even if demo_mode config is false.
    demo: bool = False

    @field_validator("account_id", "region", "environment", "application", "model", "user_fingerprint")
    @classmethod
    def strip_empty(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_date_range(self) -> "GlobalFilters":
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        return self


class PaginationParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=200)
    sort_by: str = Field(default="amount_usd", max_length=64)
    sort_dir: Literal["asc", "desc"] = "desc"

    @field_validator("sort_by")
    @classmethod
    def safe_sort_key(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or not cleaned.replace("_", "").isalnum():
            raise ValueError("sort_by must be alphanumeric/underscore")
        return cleaned


class DrilldownLevel(str):
    MONTH = "month"
    APPLICATION = "application"
    AGENT = "agent"
    INVOCATION = "invocation"


ALLOWED_EXPORT_FORMATS = {"csv", "json", "markdown"}
ALLOWED_DRILLDOWN_LEVELS = {"month", "application", "agent", "invocation"}
