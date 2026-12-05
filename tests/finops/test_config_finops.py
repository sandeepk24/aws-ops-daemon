from pathlib import Path

from aws_ops_daemon.config import load_config


def test_example_config_includes_finops_defaults() -> None:
    config = load_config(Path("/Users/sandeepkgoru/aws-ops-daemon/config.example.yaml"))
    assert config.finops.cost_explorer_enabled is True
    assert config.finops.pricing_api_enabled is True
    assert config.finops.cur_athena.enabled is False
