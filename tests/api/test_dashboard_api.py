import json
import os

from fastapi.testclient import TestClient

from aws_ops_daemon.api import create_app
from aws_ops_daemon.api.auth import API_TOKENS_ENV
from aws_ops_daemon.config.models import (
    ApiSettings,
    AppConfig,
    AppSettings,
    AwsAccountConfig,
    AwsCollectionSettings,
    AwsSettings,
    FeatureFlags,
    RecommendationEngineSettings,
    StorageSettings,
)
from aws_ops_daemon.di import ApplicationContainer


def build_config(*, auth_enabled: bool = False, demo_mode: bool = False) -> AppConfig:
    return AppConfig(
        app=AppSettings(name="aws-ops-daemon"),
        storage=StorageSettings(sqlite_path="data/test-dashboard.sqlite3"),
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
        api=ApiSettings(auth_enabled=auth_enabled, demo_mode=demo_mode),
        recommendation_engine=RecommendationEngineSettings(),
    )


def test_dashboard_overview_demo_is_labeled() -> None:
    client = TestClient(create_app(ApplicationContainer(config=build_config())))
    response = client.get("/api/v1/dashboard/overview?demo=true")
    assert response.status_code == 200
    body = response.json()
    assert body["provenance"]["mode"] == "synthetic_demo"
    assert "SYNTHETIC DEMO" in (body["provenance"]["demo_label"] or "")
    assert body["table"]["total_rows"] >= 1
    assert any(kpi["basis"] == "actual" for kpi in body["kpis"])
    assert any(kpi["basis"] == "estimated" for kpi in body["kpis"])


def test_all_dashboard_views_respond_in_demo_mode() -> None:
    client = TestClient(create_app(ApplicationContainer(config=build_config(demo_mode=True))))
    paths = [
        "/api/v1/dashboard/overview",
        "/api/v1/dashboard/costs/models",
        "/api/v1/dashboard/applications",
        "/api/v1/dashboard/users",
        "/api/v1/dashboard/prompts",
        "/api/v1/dashboard/agents",
        "/api/v1/dashboard/latency",
        "/api/v1/dashboard/rag",
        "/api/v1/dashboard/storage",
        "/api/v1/dashboard/anomalies",
        "/api/v1/dashboard/recommendations",
        "/api/v1/dashboard/optimization-tracking",
        "/api/v1/dashboard/simulator",
        "/api/v1/dashboard/graph",
        "/api/v1/dashboard/coverage",
        "/api/v1/dashboard/costs/drilldown?level=month",
        "/api/v1/dashboard/costs/drilldown?level=model",
        "/api/v1/dashboard/costs/drilldown?level=user",
        "/api/v1/dashboard/costs/drilldown?level=template",
    ]
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.json()["provenance"]["mode"] == "synthetic_demo"


def test_bedrock_overview_is_primary_landing_in_demo() -> None:
    client = TestClient(create_app(ApplicationContainer(config=build_config())))
    response = client.get("/api/v1/dashboard/overview?demo=true")
    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Bedrock Cost Overview"
    assert body["details"]["landing"] == "bedrock"
    labels = [kpi["label"].lower() for kpi in body["kpis"]]
    assert any("bedrock" in label or "expenditure" in label or "actual" in label for label in labels)


def test_recommendations_include_developer_remediation_fields_in_demo() -> None:
    client = TestClient(create_app(ApplicationContainer(config=build_config())))
    response = client.get("/api/v1/dashboard/recommendations?demo=true")
    assert response.status_code == 200
    body = response.json()
    assert body["title"] in {"Recommendations", "Developer Remediations"}
    assert body["table"]["total_rows"] >= 1


def test_export_formats() -> None:
    client = TestClient(create_app(ApplicationContainer(config=build_config())))
    for fmt in ("csv", "json", "markdown"):
        response = client.get(f"/api/v1/dashboard/export/models?demo=true&format={fmt}")
        assert response.status_code == 200
        body = response.json()
        assert body["format"] == fmt
        assert "SYNTHETIC" in body["body"] or "synthetic_demo" in body["body"]


def test_auth_rbac_restricts_prompts() -> None:
    os.environ[API_TOKENS_ENV] = json.dumps(
        [
            {"username": "viewer", "token": "viewer-token-123", "role": "viewer"},
            {"username": "prompt", "token": "prompt-token-123", "role": "prompt_reader"},
        ]
    )
    try:
        client = TestClient(
            create_app(ApplicationContainer(config=build_config(auth_enabled=True)))
        )
        denied = client.get(
            "/api/v1/dashboard/prompts?demo=true",
            headers={"Authorization": "Bearer viewer-token-123"},
        )
        assert denied.status_code == 403
        allowed = client.get(
            "/api/v1/dashboard/prompts?demo=true",
            headers={"Authorization": "Bearer prompt-token-123"},
        )
        assert allowed.status_code == 200
    finally:
        os.environ.pop(API_TOKENS_ENV, None)


def test_invalid_date_range_rejected() -> None:
    client = TestClient(create_app(ApplicationContainer(config=build_config())))
    response = client.get(
        "/api/v1/dashboard/overview?start_date=2026-12-01&end_date=2026-01-01"
    )
    assert response.status_code == 422
