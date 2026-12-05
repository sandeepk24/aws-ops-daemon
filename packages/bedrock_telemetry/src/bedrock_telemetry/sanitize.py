"""Sanitize values before they enter Bedrock requestMetadata or span attributes."""

from __future__ import annotations

import hashlib
import re
from typing import Any

# Patterns that indicate raw identity / secrets / PII / PHI-like payloads.
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE = re.compile(r"^\+?[\d\-\s().]{7,}$")
_SSN = re.compile(r"^\d{3}-\d{2}-\d{4}$")
_AWS_KEY = re.compile(r"^(AKIA|ASIA)[0-9A-Z]{16}$")
_BEARER = re.compile(r"(?i)^bearer\s+")
_PASSWORD_HINT = re.compile(r"(?i)(password|passwd|secret|api[_-]?key|authorization|ssn|dob)")
_MRN_HINT = re.compile(r"(?i)\b(mrn|patient[_-]?id|phi)\b")
_ALLOWED_KEY = re.compile(r"^[A-Za-z0-9_.:/=+\-@]{1,128}$")
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.:/=+\-@]{1,256}$")


FORBIDDEN_METADATA_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "api_key",
        "apikey",
        "authorization",
        "email",
        "phone",
        "ssn",
        "dob",
        "user_email",
        "full_name",
        "name",
        "patient_id",
        "mrn",
        "phi",
        "pii",
    }
)


def looks_like_pii(value: str) -> bool:
    text = value.strip()
    if not text:
        return False
    if _EMAIL.match(text) or _PHONE.match(text) or _SSN.match(text) or _AWS_KEY.match(text):
        return True
    if _BEARER.match(text):
        return True
    if _PASSWORD_HINT.search(text) or _MRN_HINT.search(text):
        return True
    # Spaces / free text are not allowed in requestMetadata values we emit.
    if any(ch.isspace() for ch in text) and not _SAFE_VALUE.match(text):
        return True
    return False


def sanitize_metadata_key(key: str) -> str | None:
    normalized = key.strip()
    if not normalized or normalized.lower() in FORBIDDEN_METADATA_KEYS:
        return None
    if _PASSWORD_HINT.search(normalized) or _MRN_HINT.search(normalized):
        return None
    if not _ALLOWED_KEY.match(normalized):
        return None
    return normalized


def sanitize_metadata_value(value: Any, *, allow_hash_fallback: bool = False) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if looks_like_pii(text):
        return None
    if _SAFE_VALUE.match(text):
        return text[:256]
    if allow_hash_fallback:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
        return f"pseudo:{digest}"
    return None


def pseudonymize_user_id(user_id: str | None) -> str | None:
    """Accept already-safe IDs or hash unsafe values into a pseudonymous token.

    Raw emails / phone numbers / names are never emitted.
    """
    if user_id is None:
        return None
    text = str(user_id).strip()
    if not text:
        return None
    if text.startswith(("pseudo:", "user:", "uid:")) and _SAFE_VALUE.match(text):
        return text[:256]
    if looks_like_pii(text) or not _SAFE_VALUE.match(text):
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
        return f"pseudo:{digest}"
    return text[:256]
