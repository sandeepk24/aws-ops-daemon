"""Redaction helpers that keep raw prompts out of persistence and logs."""

from __future__ import annotations

import logging
import re
from typing import Any

from aws_ops_daemon.prompts.untrusted import UntrustedText

_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.\w+\b")
_SSN_LIKE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_AWS_KEY = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_BEARER = re.compile(r"(?i)\bbearer\s+[a-z0-9._\-]+")
_LONG_HEX = re.compile(r"\b[a-f0-9]{32,}\b", re.I)


def redact_text(text: str | UntrustedText, *, max_chars: int = 120) -> str:
    raw = text.for_fingerprint() if isinstance(text, UntrustedText) else text
    scrubbed = _EMAIL.sub("[EMAIL]", raw)
    scrubbed = _SSN_LIKE.sub("[SSN]", scrubbed)
    scrubbed = _AWS_KEY.sub("[AWS_KEY]", scrubbed)
    scrubbed = _BEARER.sub("Bearer [TOKEN]", scrubbed)
    scrubbed = _LONG_HEX.sub("[HEX]", scrubbed)
    scrubbed = re.sub(r"\s+", " ", scrubbed).strip()
    if len(scrubbed) > max_chars:
        return scrubbed[: max_chars - 1] + "…"
    return scrubbed


def redact_structured(value: Any, *, depth: int = 0) -> Any:
    """Recursively replace string leaves with redacted placeholders."""
    if depth > 8:
        return "[REDACTED_DEPTH]"
    if isinstance(value, UntrustedText):
        return "[REDACTED]"
    if isinstance(value, str):
        return "[REDACTED]"
    if isinstance(value, list):
        return [redact_structured(item, depth=depth + 1) for item in value[:50]]
    if isinstance(value, dict):
        return {
            str(key): redact_structured(item, depth=depth + 1)
            for key, item in list(value.items())[:50]
        }
    return value


class PromptLogFilter(logging.Filter):
    """Logging filter that blocks obvious raw prompt/response payload dumps."""

    _BLOCK = re.compile(
        r"(inputBodyJson|outputBodyJson|\"messages\"\s*:|\"system\"\s*:)",
        re.I,
    )

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        if self._BLOCK.search(message) and len(message) > 200:
            record.msg = "[REDACTED: prompt/response content blocked from application logs]"
            record.args = ()
            return True
        return True


def install_prompt_log_filter(logger_name: str = "aws_ops_daemon.prompts") -> None:
    logger = logging.getLogger(logger_name)
    if not any(isinstance(f, PromptLogFilter) for f in logger.filters):
        logger.addFilter(PromptLogFilter())
