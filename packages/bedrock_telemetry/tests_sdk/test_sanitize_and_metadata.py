from bedrock_telemetry import TelemetryContext, build_request_metadata, use_context
from bedrock_telemetry.sanitize import looks_like_pii, pseudonymize_user_id, sanitize_metadata_value


def test_rejects_pii_and_secrets() -> None:
    assert looks_like_pii("user@example.com")
    assert looks_like_pii("AKIAIOSFODNN7EXAMPLE")
    assert looks_like_pii("Bearer super-secret-token")
    assert sanitize_metadata_value("password=hunter2") is None
    assert sanitize_metadata_value("checkout-service") == "checkout-service"


def test_pseudonymize_user_id() -> None:
    assert pseudonymize_user_id("user@example.com").startswith("pseudo:")
    assert pseudonymize_user_id("uid:abc-123") == "uid:abc-123"


def test_build_request_metadata_fields() -> None:
    ctx = TelemetryContext(
        app_id="checkout",
        environment="prod",
        agent_id="agent-1",
        tenant_id="tenant-9",
        user_id="user@example.com",
        session_id="sess-1",
        trace_id="trace-1",
        prompt_template_id="tmpl-welcome",
        prompt_version="v3",
        extra={"email": "leak@example.com", "feature_flag": "on"},
    )
    with use_context(ctx):
        metadata = build_request_metadata(
            existing={"authorization": "Bearer secret", "custom_ok": "value_1"}
        )
    assert metadata["app_id"] == "checkout"
    assert metadata["environment"] == "prod"
    assert metadata["agent_id"] == "agent-1"
    assert metadata["tenant_id"] == "tenant-9"
    assert metadata["user_id"].startswith("pseudo:")
    assert metadata["session_id"] == "sess-1"
    assert metadata["trace_id"] == "trace-1"
    assert metadata["prompt_template_id"] == "tmpl-welcome"
    assert metadata["prompt_version"] == "v3"
    assert metadata["feature_flag"] == "on"
    assert metadata["custom_ok"] == "value_1"
    assert "authorization" not in metadata
    assert "email" not in metadata
