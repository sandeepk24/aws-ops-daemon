"""Security tests: legacy API auth gates and FinOps request budgets."""

from __future__ import annotations

import json
import os
from datetime import date
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from aws_ops_daemon.api import create_app
from aws_ops_daemon.api.auth import API_TOKENS_ENV, DashboardRole, resolve_bearer_user
from aws_ops_daemon.config.models import (
    ApiSettings,
    AppConfig,
    AppSettings,
    AwsAccountConfig,
    AwsCollectionSettings,
    AwsSettings,
    CurAthenaSettings,
    FeatureFlags,
    FinOpsSettings,
    StorageSettings,
)
from aws_ops_daemon.di import ApplicationContainer
from aws_ops_daemon.finops.sources.cost_explorer import (
    CostExplorerBudgetExceeded,
    CostExplorerSource,
)
from aws_ops_daemon.finops.sources.cur_athena import (
    AthenaQueryBudgetExceeded,
    CurAthenaSource,
)
from aws_ops_daemon.aws.session import SessionTarget


def _config(*, auth_enabled: bool = False) -> AppConfig:
    return AppConfig(
        app=AppSettings(name="aws-ops-daemon"),
        storage=StorageSettings(sqlite_path="data/test-security-api.sqlite3"),
        aws=AwsSettings(
            default_region="us-east-1",
            accounts=[
                AwsAccountConfig(
                    name="shared-services",
                    account_id="111122223333",
                    role_arn="arn:aws:iam::111122223333:role/aws-ops-daemon-readonly",
                    regions=["us-east-1"],
                    enabled=True,
                )
            ],
            collection=AwsCollectionSettings(),
        ),
        features=FeatureFlags(),
        api=ApiSettings(auth_enabled=auth_enabled),
        finops=FinOpsSettings(max_cost_explorer_requests_per_run=2),
    )


def test_health_remains_public_when_auth_enabled() -> None:
    os.environ[API_TOKENS_ENV] = json.dumps(
        [{"username": "viewer", "token": "viewer-token-123", "role": "viewer"}]
    )
    try:
        client = TestClient(create_app(ApplicationContainer(config=_config(auth_enabled=True))))
        assert client.get("/health").status_code == 200
    finally:
        os.environ.pop(API_TOKENS_ENV, None)


def test_legacy_snapshot_routes_require_bearer_when_auth_enabled() -> None:
    os.environ[API_TOKENS_ENV] = json.dumps(
        [{"username": "viewer", "token": "viewer-token-123", "role": "viewer"}]
    )
    try:
        client = TestClient(create_app(ApplicationContainer(config=_config(auth_enabled=True))))
        for path in (
            "/inventory/latest",
            "/finops/latest",
            "/latency/latest",
            "/rag/latest",
            "/storage/latest",
            "/agentops/latest",
            "/recommendations/ruleset",
            "/config/status",
            "/status",
        ):
            denied = client.get(path)
            assert denied.status_code == 401, path
            allowed = client.get(path, headers={"Authorization": "Bearer viewer-token-123"})
            assert allowed.status_code == 200, path
    finally:
        os.environ.pop(API_TOKENS_ENV, None)


def test_prompts_legacy_route_requires_prompt_role() -> None:
    os.environ[API_TOKENS_ENV] = json.dumps(
        [
            {"username": "viewer", "token": "viewer-token-123", "role": "viewer"},
            {"username": "prompt", "token": "prompt-token-123", "role": "prompt_reader"},
        ]
    )
    try:
        client = TestClient(create_app(ApplicationContainer(config=_config(auth_enabled=True))))
        denied = client.get(
            "/prompts/latest", headers={"Authorization": "Bearer viewer-token-123"}
        )
        assert denied.status_code == 403
        allowed = client.get(
            "/prompts/latest", headers={"Authorization": "Bearer prompt-token-123"}
        )
        assert allowed.status_code == 200
    finally:
        os.environ.pop(API_TOKENS_ENV, None)


def test_auth_off_does_not_grant_admin() -> None:
    user = resolve_bearer_user(None, ApiSettings(auth_enabled=False))
    assert user.role == DashboardRole.ANALYST
    assert user.auth_enabled is False


def test_cost_explorer_enforces_request_budget() -> None:
    settings = FinOpsSettings(max_cost_explorer_requests_per_run=1)
    account = AwsAccountConfig(
        name="mgmt",
        account_id="111122223333",
        role_arn="arn:aws:iam::111122223333:role/readonly",
        regions=["us-east-1"],
        enabled=True,
    )
    source = CostExplorerSource(
        settings=settings,
        session_factory=MagicMock(),
        management_target=SessionTarget(account=account, region="us-east-1"),
    )
    source._consume_ce_request()
    with pytest.raises(CostExplorerBudgetExceeded, match="budget exhausted"):
        source._consume_ce_request()


def test_athena_enforces_max_queries_per_run() -> None:
    settings = FinOpsSettings(
        cur_athena=CurAthenaSettings(
            enabled=True,
            workgroup="wg",
            database="db",
            table="cur",
            output_s3_uri="s3://bucket/out/",
            max_queries_per_run=1,
        )
    )
    account = AwsAccountConfig(
        name="mgmt",
        account_id="111122223333",
        role_arn="arn:aws:iam::111122223333:role/readonly",
        regions=["us-east-1"],
        enabled=True,
    )
    factory = MagicMock()
    source = CurAthenaSource(
        settings=settings,
        session_factory=factory,
        target=SessionTarget(account=account, region="us-east-1"),
    )
    source._queries_started = 1
    with pytest.raises(AthenaQueryBudgetExceeded):
        source.collect(start=date(2026, 1, 1), end=date(2026, 1, 2))
