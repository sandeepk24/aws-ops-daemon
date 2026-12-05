"""Atomic publication of reports and snapshot sidecars."""

from __future__ import annotations

import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aws_ops_daemon.ops.sanitize import sanitize_text


class AtomicPublisher:
    """Write to staging, fsync, then rename into published/ for readers."""

    def __init__(self, staging_dir: Path, published_dir: Path) -> None:
        self.staging_dir = staging_dir
        self.published_dir = published_dir
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.published_dir.mkdir(parents=True, exist_ok=True)

    def publish_text(self, relative_name: str, body: str) -> Path:
        safe_body = sanitize_text(body)
        staging = self.staging_dir / relative_name
        staging.parent.mkdir(parents=True, exist_ok=True)
        tmp = staging.with_suffix(staging.suffix + ".tmp")
        tmp.write_text(safe_body, encoding="utf-8")
        with tmp.open("a", encoding="utf-8") as handle:
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(staging)
        published = self.published_dir / relative_name
        published.parent.mkdir(parents=True, exist_ok=True)
        # Cross-device safe: copy then replace.
        shutil.copy2(staging, published.with_suffix(published.suffix + ".tmp"))
        published.with_suffix(published.suffix + ".tmp").replace(published)
        return published

    def publish_json(self, relative_name: str, payload: dict[str, Any]) -> Path:
        stamped = {
            **payload,
            "published_at": datetime.now(UTC).isoformat(),
        }
        return self.publish_text(relative_name, json.dumps(stamped, indent=2, default=str))
