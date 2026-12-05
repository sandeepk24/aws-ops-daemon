from pathlib import Path

import pytest

from aws_ops_daemon.config import load_config
from aws_ops_daemon.config.models import AppConfig


def test_example_config_validates() -> None:
    config = load_config(Path("config.example.yaml"))

    assert isinstance(config, AppConfig)
    assert config.app.read_only is True
    assert config.app.allow_llm_invocations is False
    assert len(config.aws.accounts) == 2


def test_static_access_keys_are_rejected(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
app:
  name: aws-ops-daemon
  env: development
  log_level: INFO
  read_only: true
  allow_llm_invocations: false
storage:
  sqlite_path: ./data/test.sqlite3
aws:
  default_region: us-east-1
  aws_access_key_id: bad
  accounts:
    - name: shared-services
      account_id: "111122223333"
      role_arn: arn:aws:iam::111122223333:role/aws-ops-daemon-readonly
      regions: [us-east-1]
      enabled: true
  collection:
    incremental: true
    default_lookback_hours: 24
    max_parallel_accounts: 1
    max_parallel_regions: 1
features:
  bedrock_finops: true
  agentops: true
  prompt_analytics: true
  rag_optimization: true
  latency_analysis: true
api:
  host: 127.0.0.1
  port: 8080
""",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="static AWS credentials are not allowed"):
        load_config(config_path)
