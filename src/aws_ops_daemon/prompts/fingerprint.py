"""Keyed HMAC fingerprints for repeated-prompt detection and pseudonymous attribution."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from dataclasses import dataclass

from aws_ops_daemon.config.models import PromptAnalyticsSettings
from aws_ops_daemon.prompts.models import PrincipalKind
from aws_ops_daemon.prompts.untrusted import UntrustedText

_TEMPLATE_NOISE = re.compile(r"\b[\w.+-]+@[\w.-]+\.\w+\b|\b\d{4,}\b")


@dataclass(frozen=True)
class HmacFingerprinter:
    """HMAC-SHA256 fingerprints keyed by an env-provided secret."""

    key: bytes
    prefix_chars: int = 512

    @classmethod
    def from_settings(cls, settings: PromptAnalyticsSettings) -> "HmacFingerprinter":
        raw = os.environ.get(settings.hmac_key_env_var, "").strip()
        if not raw:
            if settings.allow_insecure_hmac_fallback:
                # Explicit opt-in for local/unit runs only — never default in production.
                raw = f"insecure-dev-fallback:{settings.hmac_key_env_var}"
            else:
                raise ValueError(
                    f"Missing HMAC key env var {settings.hmac_key_env_var}. "
                    "Set it for pseudonymous attribution, or set "
                    "prompts.allow_insecure_hmac_fallback=true only for local development."
                )
        return cls(key=raw.encode("utf-8"), prefix_chars=settings.fingerprint_prefix_chars)

    def fingerprint_text(self, text: UntrustedText | str, *, purpose: str) -> str:
        payload = text.for_fingerprint() if isinstance(text, UntrustedText) else text
        digest = hmac.new(
            self.key,
            f"{purpose}\n{payload}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return f"hmac-sha256:{digest}"

    def prompt_fingerprint(self, text: UntrustedText | str) -> str:
        return self.fingerprint_text(text, purpose="prompt")

    def prefix_fingerprint(self, text: UntrustedText | str) -> str:
        if isinstance(text, UntrustedText):
            return self.fingerprint_text(text.prefix(self.prefix_chars), purpose="prompt_prefix")
        return self.fingerprint_text(text[: self.prefix_chars], purpose="prompt_prefix")

    def template_fingerprint(self, text: UntrustedText | str) -> str:
        raw = text.for_fingerprint() if isinstance(text, UntrustedText) else text
        normalized = _TEMPLATE_NOISE.sub("{N}", raw)
        normalized = re.sub(r"\s+", " ", normalized).strip().lower()
        return self.fingerprint_text(normalized, purpose="prompt_template")

    def request_fingerprint(self, parts: list[str]) -> str:
        joined = "\n".join(parts)
        return self.fingerprint_text(joined, purpose="full_request")

    def principal_fingerprint(self, principal_arn: str | None) -> tuple[str | None, PrincipalKind]:
        """Pseudonymous attribution that never invents end-user identity from roles."""
        if not principal_arn:
            return None, PrincipalKind.UNKNOWN
        kind = classify_principal(principal_arn)
        # For shared/assumed roles, fingerprint the role identity only. Session
        # names are ignored so we never infer individual users from shared roles.
        stable = _stable_principal_for_fingerprint(principal_arn, kind)
        return self.fingerprint_text(stable, purpose=f"principal:{kind.value}"), kind


def classify_principal(principal_arn: str) -> PrincipalKind:
    lowered = principal_arn.lower()
    if ":user/" in lowered:
        return PrincipalKind.IAM_USER
    if ":assumed-role/" in lowered:
        return PrincipalKind.ASSUMED_ROLE
    if ":role/" in lowered:
        return PrincipalKind.SHARED_ROLE
    if ":aws-account:" in lowered or "amazonaws.com" in lowered:
        return PrincipalKind.SERVICE
    return PrincipalKind.UNKNOWN


def _stable_principal_for_fingerprint(principal_arn: str, kind: PrincipalKind) -> str:
    if kind == PrincipalKind.ASSUMED_ROLE:
        # arn:aws:sts::ACCOUNT:assumed-role/ROLE_NAME/SESSION -> role ARN form
        match = re.match(
            r"arn:aws(?:-[a-z]+)?:sts::(\d{12}):assumed-role/([^/]+)/",
            principal_arn,
        )
        if match:
            account, role = match.group(1), match.group(2)
            return f"arn:aws:iam::{account}:role/{role}"
    return principal_arn
