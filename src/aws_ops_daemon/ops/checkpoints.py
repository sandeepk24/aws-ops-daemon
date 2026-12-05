"""Incremental collection checkpoints for recovery and frequency gating."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from aws_ops_daemon.ops.sanitize import sanitize_text


class CollectionCheckpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lens: str
    account_id: str
    region: str
    last_success_end: datetime | None = None
    last_attempt_start: datetime | None = None
    last_attempt_end: datetime | None = None
    last_status: str = "never"
    failure_count: int = 0
    last_error: str | None = None
    notes: list[str] = Field(default_factory=list)


class CheckpointStore:
    def __init__(self, checkpoint_dir: Path) -> None:
        self.checkpoint_dir = checkpoint_dir
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, lens: str, account_id: str, region: str) -> Path:
        safe = f"{lens}__{account_id}__{region}.json".replace("/", "_")
        return self.checkpoint_dir / safe

    def load(self, lens: str, account_id: str, region: str) -> CollectionCheckpoint:
        path = self._path(lens, account_id, region)
        if not path.exists():
            return CollectionCheckpoint(lens=lens, account_id=account_id, region=region)
        return CollectionCheckpoint.model_validate_json(path.read_text())

    def save(self, checkpoint: CollectionCheckpoint) -> None:
        path = self._path(checkpoint.lens, checkpoint.account_id, checkpoint.region)
        tmp = path.with_suffix(".tmp")
        payload = checkpoint.model_copy(
            update={
                "last_error": sanitize_text(checkpoint.last_error)
                if checkpoint.last_error
                else None
            }
        )
        tmp.write_text(payload.model_dump_json(indent=2))
        tmp.replace(path)

    def mark_attempt(self, lens: str, account_id: str, region: str) -> CollectionCheckpoint:
        cp = self.load(lens, account_id, region)
        cp.last_attempt_start = datetime.now(UTC)
        cp.last_status = "running"
        self.save(cp)
        return cp

    def mark_success(
        self,
        lens: str,
        account_id: str,
        region: str,
        *,
        window_end: datetime,
        note: str | None = None,
    ) -> CollectionCheckpoint:
        cp = self.load(lens, account_id, region)
        now = datetime.now(UTC)
        cp.last_attempt_end = now
        cp.last_success_end = window_end if window_end.tzinfo else window_end.replace(tzinfo=UTC)
        cp.last_status = "success"
        cp.failure_count = 0
        cp.last_error = None
        if note:
            cp.notes = [*cp.notes[-19:], sanitize_text(note)]
        self.save(cp)
        return cp

    def mark_failure(
        self,
        lens: str,
        account_id: str,
        region: str,
        error: str,
    ) -> CollectionCheckpoint:
        cp = self.load(lens, account_id, region)
        cp.last_attempt_end = datetime.now(UTC)
        cp.last_status = "failed"
        cp.failure_count += 1
        cp.last_error = sanitize_text(error)[:2000]
        self.save(cp)
        return cp

    def list_all(self) -> list[CollectionCheckpoint]:
        items: list[CollectionCheckpoint] = []
        for path in sorted(self.checkpoint_dir.glob("*.json")):
            try:
                items.append(CollectionCheckpoint.model_validate_json(path.read_text()))
            except Exception:  # noqa: BLE001
                continue
        return items
