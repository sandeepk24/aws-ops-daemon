"""Authenticated principals and role-based authorization for the dashboard API."""

import hashlib
import hmac
import json
import os
from enum import StrEnum
from typing import Annotated, Optional

from fastapi import Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.config.models import ApiSettings

API_TOKENS_ENV = "AWS_OPS_DAEMON_API_TOKENS"


class DashboardRole(StrEnum):
    VIEWER = "viewer"
    ANALYST = "analyst"
    PROMPT_READER = "prompt_reader"
    ADMIN = "admin"


_ROLE_RANK: dict[DashboardRole, int] = {
    DashboardRole.VIEWER: 1,
    DashboardRole.ANALYST: 2,
    DashboardRole.PROMPT_READER: 3,
    DashboardRole.ADMIN: 4,
}

PROMPT_ACCESS_ROLES = {DashboardRole.PROMPT_READER, DashboardRole.ADMIN}


class AuthUser(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str
    role: DashboardRole
    auth_enabled: bool = False


class TokenRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1)
    token: str = Field(min_length=8)
    role: DashboardRole


def load_token_records() -> list[TokenRecord]:
    raw = os.environ.get(API_TOKENS_ENV, "").strip()
    if not raw:
        return []
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{API_TOKENS_ENV} must be valid JSON") from exc
    if not isinstance(payload, list):
        raise ValueError(f"{API_TOKENS_ENV} must be a JSON array")
    return [TokenRecord.model_validate(item) for item in payload]


def _token_digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def resolve_bearer_user(authorization: str | None, settings: ApiSettings) -> AuthUser:
    if not settings.auth_enabled:
        # Auth-off is local/dev only: grant analyst (not admin) so prompt bodies stay gated.
        return AuthUser(username="anonymous", role=DashboardRole.ANALYST, auth_enabled=False)

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization Bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    presented = authorization.split(" ", 1)[1].strip()
    if not presented:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Empty bearer token")

    records = load_token_records()
    if not records:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"auth_enabled but no tokens configured in {API_TOKENS_ENV}",
        )

    presented_digest = _token_digest(presented)
    for record in records:
        if hmac.compare_digest(presented_digest, _token_digest(record.token)):
            return AuthUser(username=record.username, role=record.role, auth_enabled=True)

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API token")


def require_role(user: AuthUser, minimum: DashboardRole) -> None:
    if _ROLE_RANK[user.role] < _ROLE_RANK[minimum]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"role {user.role.value} lacks required privilege {minimum.value}",
        )


def require_prompt_access(user: AuthUser) -> None:
    # When auth is disabled, prompt analytics remains available for local demo only.
    if not user.auth_enabled:
        return
    if user.role not in PROMPT_ACCESS_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="prompt analytics requires prompt_reader or admin role",
        )


def make_auth_dependency(settings: ApiSettings):
    def _auth(
        authorization: Annotated[Optional[str], Header()] = None,
    ) -> AuthUser:
        return resolve_bearer_user(authorization, settings)

    return _auth
