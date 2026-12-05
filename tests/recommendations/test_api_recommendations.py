from fastapi.testclient import TestClient

from aws_ops_daemon.api import create_app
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


def build_config() -> AppConfig:
    return AppConfig(
        app=AppSettings(name="aws-ops-daemon"),
        storage=StorageSettings(sqlite_path="data/test-recs.sqlite3"),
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
        api=ApiSettings(),
        recommendation_engine=RecommendationEngineSettings(),
    )


def test_recommendations_ruleset_endpoint() -> None:
    client = TestClient(create_app(ApplicationContainer(config=build_config())))
    response = client.get("/recommendations/ruleset")
    assert response.status_code == 200
    body = response.json()
    assert body["ruleset_id"] == "aws-ops-daemon-default"
    assert body["version"] == "1.0.0"
    assert body["rule_count"] == 12
    assert body["auto_apply_remediations"] is False
    assert body["claim_guaranteed_savings"] is False


def test_recommendations_evaluate_endpoint() -> None:
    client = TestClient(create_app(ApplicationContainer(config=build_config())))
    response = client.post(
        "/recommendations/evaluate",
        json={
            "account_id": "111122223333",
            "environment": "prod",
            "measurement_period": "2026-11",
            "metrics": {
                "avg_input_tokens": 12000,
                "estimated_input_token_spend_usd": 500,
                "avg_output_tokens": 2500,
                "estimated_output_token_spend_usd": 200,
            },
            "labels": {"top_prompt_template": "tmpl-a"},
            "include_what_if": True,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["finding_count"] >= 2
    assert body["auto_applied"] is False
    assert body["savings_guaranteed"] is False
    assert body["double_counting_prevented"] is True
    assert all(f["savings_guaranteed"] is False for f in body["findings"])
    for finding in body["findings"]:
        assert "remediation_steps" in finding
        assert "validation_plan" in finding
        assert "rollback_plan" in finding
        assert "root_cause_hypothesis" in finding
