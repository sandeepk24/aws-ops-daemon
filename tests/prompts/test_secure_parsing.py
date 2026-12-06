from aws_ops_daemon.config.models import PromptAnalyticsSettings
from aws_ops_daemon.prompts.fingerprint import HmacFingerprinter, classify_principal
from aws_ops_daemon.prompts.models import LogSourceKind, PrincipalKind
from aws_ops_daemon.prompts.parsing import parse_invocation_log_event
from aws_ops_daemon.prompts.redaction import redact_text
from aws_ops_daemon.prompts.untrusted import UntrustedText
from tests.prompts.synthetic import (
    converse_event,
    invoke_model_anthropic_event,
    invoke_model_titan_event,
)


def test_untrusted_text_does_not_leak_via_str() -> None:
    blob = UntrustedText("secret prompt contents")
    assert "secret" not in str(blob)
    assert "secret" not in repr(blob)
    assert blob.char_length > 0


def test_assumed_role_sessions_share_fingerprint_without_user_inference() -> None:
    fp = HmacFingerprinter(key=b"test-key")
    a, kind_a = fp.principal_fingerprint(
        "arn:aws:sts::111122223333:assumed-role/AppRole/session-alice"
    )
    b, kind_b = fp.principal_fingerprint(
        "arn:aws:sts::111122223333:assumed-role/AppRole/session-bob"
    )
    assert kind_a == PrincipalKind.ASSUMED_ROLE
    assert kind_b == PrincipalKind.ASSUMED_ROLE
    assert a == b
    assert classify_principal("arn:aws:iam::111122223333:user/alice") == PrincipalKind.IAM_USER


def test_parse_converse_and_invoke_adapters() -> None:
    settings = PromptAnalyticsSettings(persist_raw_content=False)
    fingerprinter = HmacFingerprinter(key=b"unit-test-key", prefix_chars=64)

    converse = parse_invocation_log_event(
        converse_event(user_text="Hello AKIAIOSFODNN7EXAMPLE user@example.com"),
        settings=settings,
        fingerprinter=fingerprinter,
        source_kind=LogSourceKind.SYNTHETIC,
    )
    assert converse.schema_adapter.startswith("converse:")
    assert converse.input_tokens == 100
    assert converse.output_tokens == 50
    assert converse.latency_ms == 200
    assert converse.principal_arn is None
    assert converse.raw_content_persisted is False
    assert converse.redacted_preview is None
    assert converse.application == "checkout"
    assert converse.prompt_fingerprint
    assert converse.input_token_basis.value == "measured"
    assert converse.context_components is not None
    assert converse.context_components.measured_input_tokens == 100

    anthropic = parse_invocation_log_event(
        invoke_model_anthropic_event(),
        settings=settings,
        fingerprinter=fingerprinter,
        source_kind=LogSourceKind.SYNTHETIC,
    )
    assert anthropic.operation.value == "InvokeModel"
    assert anthropic.schema_adapter == "invoke:anthropic"
    assert anthropic.principal_kind == PrincipalKind.IAM_USER

    titan = parse_invocation_log_event(
        invoke_model_titan_event(),
        settings=settings,
        fingerprinter=fingerprinter,
        source_kind=LogSourceKind.SYNTHETIC,
    )
    assert titan.operation.value == "InvokeModelWithResponseStream"
    assert titan.schema_adapter == "invoke:amazon_titan"
    assert titan.principal_kind == PrincipalKind.SHARED_ROLE


def test_redaction_scrubs_secrets() -> None:
    text = redact_text("token AKIAIOSFODNN7EXAMPLE and user@example.com")
    assert "AKIA" not in text
    assert "@" not in text
    assert "[AWS_KEY]" in text
    assert "[EMAIL]" in text
