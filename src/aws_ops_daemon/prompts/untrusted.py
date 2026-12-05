"""Opaque container for prompt/response material treated as untrusted data.

Collected prompt content must never be interpreted as executable instructions,
interpolated into application prompts, or written to logs in raw form.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UntrustedText:
    """Opaque untrusted text. Prefer fingerprints/lengths over raw access."""

    _value: str

    def __post_init__(self) -> None:
        # Prevent accidental str() / repr() leakage in logs and exceptions.
        object.__setattr__(self, "_value", self._value if self._value is not None else "")

    def __str__(self) -> str:  # pragma: no cover - safety
        return "[UNTRUSTED_REDACTED]"

    def __repr__(self) -> str:  # pragma: no cover - safety
        return f"UntrustedText(chars={len(self._value)})"

    @property
    def char_length(self) -> int:
        return len(self._value)

    def for_fingerprint(self) -> str:
        """Return raw bytes only for keyed HMAC fingerprinting in-process."""
        return self._value

    def prefix(self, n: int) -> "UntrustedText":
        return UntrustedText(self._value[: max(0, n)])

    def is_empty(self) -> bool:
        return not self._value
