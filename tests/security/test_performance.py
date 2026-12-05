"""Performance guards using synthetic data (no live AWS)."""

from __future__ import annotations

import time
from pathlib import Path

from aws_ops_daemon.api.dashboard.schemas import TableColumn
from aws_ops_daemon.api.dashboard.service import _paginate
from aws_ops_daemon.api.filters import PaginationParams
from aws_ops_daemon.db.sqlite_util import connect_sqlite


def test_paginate_large_synthetic_table_is_bounded() -> None:
    rows = [{"id": i, "value": f"row-{i}"} for i in range(50_000)]
    started = time.perf_counter()
    page = _paginate(
        rows,
        PaginationParams(page=200, page_size=50, sort_by="id", sort_dir="asc"),
        columns=[
            TableColumn(key="id", label="ID"),
            TableColumn(key="value", label="Value"),
        ],
    )
    elapsed = time.perf_counter() - started
    assert page.total_rows == 50_000
    assert len(page.rows) == 50
    assert page.rows[0]["id"] == 9950
    # Sort + slice of 50k dict rows should stay well under a second locally.
    assert elapsed < 2.0


def test_sqlite_wal_handles_rapid_read_write_cycle(tmp_path: Path) -> None:
    db = tmp_path / "perf.sqlite3"
    with connect_sqlite(db) as conn:
        conn.execute("CREATE TABLE metrics (id INTEGER PRIMARY KEY, value REAL)")
        conn.executemany(
            "INSERT INTO metrics(value) VALUES (?)",
            [(float(i),) for i in range(5_000)],
        )
        conn.commit()

    started = time.perf_counter()
    with connect_sqlite(db) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.executemany(
            "INSERT INTO metrics(value) VALUES (?)",
            [(float(i),) for i in range(1_000)],
        )
        writer.commit()
    with connect_sqlite(db) as reader:
        count = reader.execute("SELECT COUNT(*) FROM metrics").fetchone()[0]
    elapsed = time.perf_counter() - started
    assert count == 6_000
    assert elapsed < 2.0


def test_connect_sqlite_sets_wal_and_busy_timeout(tmp_path: Path) -> None:
    db = tmp_path / "pragma.sqlite3"
    with connect_sqlite(db) as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        busy = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
    assert str(mode).lower() == "wal"
    assert int(busy) >= 30000
