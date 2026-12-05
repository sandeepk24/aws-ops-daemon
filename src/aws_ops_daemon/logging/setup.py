"""Structured logging setup."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from aws_ops_daemon.ops.sanitize import sanitize_text


class JsonFormatter(logging.Formatter):
    """Render log records as JSON objects with credential redaction."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": sanitize_text(record.getMessage()),
        }
        request_id = getattr(record, "request_id", None)
        if request_id is not None:
            payload["request_id"] = request_id
        return json.dumps(payload, separators=(",", ":"))


def configure_logging(level: str) -> None:
    """Configure root logging for the application."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(level.upper())
