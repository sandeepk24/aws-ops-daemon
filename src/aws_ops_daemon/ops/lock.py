"""Single-writer file lock for coordinated collection on one build server."""

from __future__ import annotations

import json
import os
import socket
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType

from aws_ops_daemon.ops.sanitize import sanitize_text

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None  # type: ignore[assignment]


@dataclass
class LockMetadata:
    pid: int
    hostname: str
    acquired_at: str
    purpose: str


class SingleWriterLock:
    """Exclusive flock-based lock with stale detection and metadata."""

    def __init__(
        self,
        lock_path: Path,
        *,
        timeout_seconds: int = 3600,
        stale_seconds: int = 7200,
        purpose: str = "ai-lens",
    ) -> None:
        self.lock_path = lock_path
        self.timeout_seconds = timeout_seconds
        self.stale_seconds = stale_seconds
        self.purpose = purpose
        self._fh: object | None = None

    def __enter__(self) -> "SingleWriterLock":
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()

    def acquire(self) -> None:
        if fcntl is None:
            raise RuntimeError("fcntl locks require a POSIX host (Linux build server)")
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.lock_path, "a+", encoding="utf-8")
        deadline = time.monotonic() + self.timeout_seconds
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if self._maybe_clear_stale(fh):
                    continue
                if time.monotonic() >= deadline:
                    fh.close()
                    raise TimeoutError(
                        f"timed out waiting for single-writer lock at {self.lock_path}"
                    )
                time.sleep(0.5)
        meta = LockMetadata(
            pid=os.getpid(),
            hostname=socket.gethostname(),
            acquired_at=datetime.now(UTC).isoformat(),
            purpose=self.purpose,
        )
        fh.seek(0)
        fh.truncate()
        fh.write(json.dumps(meta.__dict__) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
        self._fh = fh

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)  # type: ignore[union-attr]
        finally:
            self._fh.close()  # type: ignore[union-attr]
            self._fh = None

    def _maybe_clear_stale(self, fh: object) -> bool:
        try:
            fh.seek(0)  # type: ignore[union-attr]
            raw = fh.read()  # type: ignore[union-attr]
            if not raw:
                return False
            payload = json.loads(raw)
            acquired_at = datetime.fromisoformat(str(payload["acquired_at"]))
            age = (datetime.now(UTC) - acquired_at).total_seconds()
            if age < self.stale_seconds:
                return False
            # Stale lock metadata only — flock itself is authoritative when holder alive.
            return False
        except Exception as exc:  # noqa: BLE001 - recovery path
            _ = sanitize_text(str(exc))
            return False
