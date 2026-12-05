"""ai-lens doctor: readiness checks without exposing credentials."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import boto3

from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.ops.checkpoints import CheckpointStore
from aws_ops_daemon.ops.env import validate_environment
from aws_ops_daemon.ops.sanitize import sanitize_text


@dataclass
class DoctorReport:
    healthy: bool
    checks: list[dict[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def run_doctor(config: AppConfig) -> DoctorReport:
    report = DoctorReport(healthy=True)
    env = validate_environment(config)
    report.warnings.extend(env.warnings)
    report.errors.extend(env.errors)
    for note in env.notes:
        report.checks.append({"name": "environment", "status": "ok", "detail": note})
    if not env.ok:
        report.healthy = False
        report.checks.append(
            {"name": "environment", "status": "error", "detail": "environment validation failed"}
        )
    else:
        report.checks.append(
            {"name": "environment", "status": "ok", "detail": "paths writable; config safety flags reviewed"}
        )

    # Config already forbids static credential keys; confirm sqlite path parent.
    sqlite = Path(config.storage.sqlite_path)
    report.checks.append(
        {
            "name": "sqlite",
            "status": "ok" if sqlite.parent.exists() else "error",
            "detail": f"path={sqlite}",
        }
    )
    if not sqlite.parent.exists():
        report.healthy = False
        report.errors.append(f"sqlite parent missing: {sqlite.parent}")

    store = CheckpointStore(config.ops.checkpoint_dir)
    cps = store.list_all()
    failed = [c for c in cps if c.last_status == "failed"]
    report.checks.append(
        {
            "name": "checkpoints",
            "status": "warn" if failed else "ok",
            "detail": f"{len(cps)} checkpoints; {len(failed)} failed",
        }
    )
    if failed:
        report.warnings.append(f"{len(failed)} lens checkpoint(s) last failed; review recovery")

    # STS identity via ambient chain — never print access keys.
    try:
        sts = boto3.client("sts", region_name=config.aws.default_region)
        identity = sts.get_caller_identity()
        arn = sanitize_text(str(identity.get("Arn", "unknown")))
        account = str(identity.get("Account", "unknown"))
        report.checks.append(
            {
                "name": "iam_identity",
                "status": "ok",
                "detail": f"account={account} arn={arn}",
            }
        )
    except Exception as exc:  # noqa: BLE001
        report.healthy = False
        detail = sanitize_text(str(exc))
        report.errors.append(f"IAM identity check failed: {detail}")
        report.checks.append({"name": "iam_identity", "status": "error", "detail": detail})

    lock_path = Path(config.ops.lock_path)
    report.checks.append(
        {
            "name": "lock_path",
            "status": "ok",
            "detail": f"lock={lock_path} exists={lock_path.exists()}",
        }
    )

    if report.errors:
        report.healthy = False
    return report
