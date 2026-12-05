"""Bounded concurrency helpers for multi-account inventory discovery."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import TypeVar

T = TypeVar("T")
R = TypeVar("R")


def run_bounded(
    items: Sequence[T],
    worker: Callable[[T], R],
    *,
    max_workers: int,
) -> list[R]:
    """Execute worker over items with a hard concurrency ceiling.

    Results are returned in completion order. Exceptions are not swallowed;
    callers that need partial failure should catch inside ``worker``.
    """
    if not items:
        return []
    workers = max(1, min(max_workers, len(items)))
    if workers == 1:
        return [worker(item) for item in items]

    results: list[R] = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(worker, item) for item in items]
        for future in as_completed(futures):
            results.append(future.result())
    return results


def chunked(items: Iterable[T], size: int) -> list[list[T]]:
    """Split an iterable into fixed-size chunks."""
    bucket: list[T] = []
    chunks: list[list[T]] = []
    for item in items:
        bucket.append(item)
        if len(bucket) >= size:
            chunks.append(bucket)
            bucket = []
    if bucket:
        chunks.append(bucket)
    return chunks
