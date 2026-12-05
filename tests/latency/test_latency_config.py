from pathlib import Path

from aws_ops_daemon.config import load_config


def test_example_config_includes_latency_defaults() -> None:
    config = load_config(Path("/Users/sandeepkgoru/aws-ops-daemon/config.example.yaml"))
    assert config.latency.cloudwatch_enabled is True
    assert config.latency.xray_spans_enabled is False
    assert config.latency.max_query_window_hours == 24
    assert "p95" in config.latency.extended_statistics
    assert "AWS/Bedrock" in config.latency.preferred_namespaces
