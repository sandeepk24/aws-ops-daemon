"""Load and validate versioned YAML recommendation rulesets."""

from __future__ import annotations

from pathlib import Path

import yaml

from aws_ops_daemon.recommendations.engine.schema import RecommendationRuleset

DEFAULT_RULESET_PATH = (
    Path(__file__).resolve().parent.parent / "rulesets" / "v1" / "default.yaml"
)


def default_ruleset_path() -> Path:
    return DEFAULT_RULESET_PATH


def load_ruleset(path: Path | None = None) -> RecommendationRuleset:
    ruleset_path = path or default_ruleset_path()
    if not ruleset_path.exists():
        raise FileNotFoundError(f"recommendation ruleset not found: {ruleset_path}")
    raw = yaml.safe_load(ruleset_path.read_text())
    if not isinstance(raw, dict):
        raise ValueError("ruleset YAML must be a mapping")
    return RecommendationRuleset.model_validate(raw)
