"""Environment validation for production deploy on the build server."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.ops.sanitize import assert_no_static_credential_env


@dataclass
class EnvCheckResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def validate_environment(config: AppConfig, *, environ: dict[str, str] | None = None) -> EnvCheckResult:
    env = environ if environ is not None else dict(os.environ)
    result = EnvCheckResult(ok=True)

    result.warnings.extend(assert_no_static_credential_env(env))
    if config.ops.require_host_iam_credentials and result.warnings:
        # Warnings about static keys are not hard failures unless required to use role-only.
        result.notes.append(
            "Host IAM credentials are required; unset static AWS_* keys when using instance roles."
        )

    for path in (
        config.ops.data_dir,
        config.ops.checkpoint_dir,
        config.ops.report_dir,
        config.ops.staging_dir,
        config.ops.published_dir,
        config.ops.lock_path.parent,
        config.storage.sqlite_path.parent,
    ):
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            result.ok = False
            result.errors.append(f"cannot create {path}: {exc}")

    if shutil.disk_usage(str(config.ops.data_dir)).free < 100 * 1024 * 1024:
        result.warnings.append("Less than 100 MiB free under ops.data_dir")

    if not config.app.read_only:
        result.warnings.append("app.read_only is false — production should keep read-only true")
    if config.app.allow_llm_invocations:
        result.warnings.append("allow_llm_invocations is true — keep disabled unless explicitly required")

    if config.api.demo_mode:
        result.warnings.append("api.demo_mode is true — disable for production live dashboards")

    if not config.api.auth_enabled:
        msg = "api.auth_enabled is false — anonymous callers receive analyst access"
        if config.app.env.value in {"production", "staging"}:
            result.ok = False
            result.errors.append(msg)
        else:
            result.warnings.append(msg)

    hmac_env = config.prompts.hmac_key_env_var
    if config.features.prompt_analytics and not env.get(hmac_env, "").strip():
        if config.prompts.allow_insecure_hmac_fallback:
            result.warnings.append(
                f"{hmac_env} unset with allow_insecure_hmac_fallback=true (dev only)"
            )
        elif config.app.env.value in {"production", "staging"}:
            result.ok = False
            result.errors.append(f"{hmac_env} must be set when prompt_analytics is enabled")
        else:
            result.warnings.append(
                f"{hmac_env} unset — set it or prompts.allow_insecure_hmac_fallback for local runs"
            )

    # Never print secret values; only presence of AWS_PROFILE / region hints.
    if env.get("AWS_PROFILE"):
        result.notes.append("AWS_PROFILE is set (name only; value not logged).")
    if env.get("AWS_REGION") or env.get("AWS_DEFAULT_REGION"):
        result.notes.append("AWS region env is set.")
    else:
        result.notes.append(
            f"No AWS_REGION env; default_region={config.aws.default_region} from config will be used."
        )

    if not any(a.enabled for a in config.aws.accounts):
        result.ok = False
        result.errors.append("no enabled AWS accounts in config")

    missing_external = [
        a.name for a in config.aws.accounts if a.enabled and not a.external_id
    ]
    if missing_external:
        msg = (
            "enabled accounts missing external_id for AssumeRole isolation: "
            + ", ".join(missing_external)
        )
        if config.ops.require_external_id_on_assume_role:
            result.ok = False
            result.errors.append(msg)
        else:
            result.warnings.append(msg + " (recommended for cross-account isolation)")

    return result
