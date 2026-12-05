"""Redact secrets from strings before logging, reports, or doctor output."""

from __future__ import annotations

import re

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"(?i)(aws_secret_access_key|aws_session_token|secret_access_key|session_token)\s*[:=]\s*\S+"
        ),
        r"\1=[REDACTED]",
    ),
    (re.compile(r"(?i)(authorization:\s*bearer\s+)\S+"), r"\1[REDACTED]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_ACCESS_KEY_ID]"),
    (re.compile(r"(?i)((?:password|passwd|api[_-]?key|token)\s*[:=]\s*)\S+"), r"\1[REDACTED]"),
    (re.compile(r"\b[A-Za-z0-9/+=]{40,}\b"), "[REDACTED]"),
]


def sanitize_text(value: str) -> str:
    redacted = value
    for pattern, repl in _PATTERNS:
        redacted = pattern.sub(repl, redacted)
    return redacted


def assert_no_static_credential_env(environ: dict[str, str]) -> list[str]:
    """Return warnings for dangerous env vars; never echo their values."""
    forbidden = {
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_SECURITY_TOKEN",
    }
    present = sorted(key for key in forbidden if environ.get(key))
    if not present:
        return []
    return [
        "Static AWS credential environment variables are set ("
        + ", ".join(present)
        + "). Prefer the build-server IAM instance/role profile and unset these."
    ]
