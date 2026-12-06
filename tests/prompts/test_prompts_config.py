from pathlib import Path

from aws_ops_daemon.config import load_config


def test_example_config_includes_prompt_defaults() -> None:
    config = load_config(Path("/Users/sandeepkgoru/aws-ops-daemon/config.example.yaml"))
    assert config.prompts.cloudwatch_logs_enabled is True
    assert config.prompts.persist_raw_content is False
    assert config.prompts.allow_content_inspection is False
    assert config.prompts.attach_pricing_estimates is True
    assert config.prompts.excessive_model_calls_per_session_threshold == 8
    assert config.prompts.hmac_key_env_var == "AWS_OPS_DAEMON_PROMPT_HMAC_KEY"
