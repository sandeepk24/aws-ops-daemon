"""Configuration loader for YAML-based settings."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from aws_ops_daemon.config.models import AppConfig


def load_config(path: str | Path) -> AppConfig:
    """Load and validate configuration from a YAML file."""
    config_path = Path(path)
    raw_config = _read_yaml_mapping(config_path)
    return AppConfig.validate_raw_config(raw_config)


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    """Read a YAML file and require a mapping at the document root."""
    content = path.read_text(encoding="utf-8")
    loaded = yaml.safe_load(content)
    if not isinstance(loaded, dict):
        msg = "config file must contain a YAML mapping at the document root"
        raise ValueError(msg)
    return loaded
