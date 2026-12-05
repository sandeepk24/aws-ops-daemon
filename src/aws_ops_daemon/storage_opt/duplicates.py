"""Detect potential duplicate documents from checksums and metadata.

Identical ETags alone never prove identical content (multipart uploads, encryption
variants, and checksum-enabled objects can share or diverge independently of ETag).
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Any

from aws_ops_daemon.config.models import StorageOptimizationSettings
from aws_ops_daemon.storage_opt.models import DuplicateCandidateGroup, DuplicateConfidence


def detect_duplicate_groups(
    inventory_rows: list[dict[str, Any]],
    settings: StorageOptimizationSettings,
) -> list[DuplicateCandidateGroup]:
    checksum_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    metadata_groups: dict[tuple[str, float | None], list[dict[str, Any]]] = defaultdict(list)
    etag_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for row in inventory_rows:
        key = row.get("key")
        if not key:
            continue
        checksum = row.get("checksum")
        algo = row.get("checksum_algorithm") or "unknown"
        if checksum:
            checksum_groups[(str(algo), str(checksum))].append(row)
            continue
        size = row.get("size")
        # Strong metadata: same size + normalized key basename is still weak; require
        # additional identical storage class + matching non-etag fingerprint fields.
        basename = str(key).rsplit("/", 1)[-1]
        storage_class = str(row.get("storage_class") or "")
        metadata_groups[(f"{basename}|{storage_class}", float(size) if size is not None else None)].append(row)
        etag = row.get("etag")
        if etag:
            etag_groups[str(etag)].append(row)

    groups: list[DuplicateCandidateGroup] = []
    groups.extend(
        _groups_from_map(
            checksum_groups,
            confidence=DuplicateConfidence.CHECKSUM_MATCH,
            settings=settings,
            note="Matched on inventory checksum fields.",
        )
    )
    groups.extend(
        _groups_from_map(
            metadata_groups,
            confidence=DuplicateConfidence.STRONG_METADATA,
            settings=settings,
            note="Matched on basename+storage_class+size without checksum; verify before deletion.",
            min_size_bytes=1,
        )
    )
    # ETag groups are reported separately as inconclusive.
    for etag, rows in etag_groups.items():
        if len(rows) < settings.duplicate_group_min_size:
            continue
        # Skip if already covered by checksum grouping for all members.
        if all(row.get("checksum") for row in rows):
            continue
        total = sum(float(row.get("size") or 0) for row in rows)
        group_id = "etag:" + hashlib.sha256(etag.encode()).hexdigest()[:12]
        groups.append(
            DuplicateCandidateGroup(
                group_id=group_id,
                confidence=DuplicateConfidence.ETAG_INCONCLUSIVE,
                object_count=len(rows),
                total_bytes=total,
                etag=etag,
                sample_keys=[str(row.get("key")) for row in rows[:5] if row.get("key")],
                notes=[
                    "Identical ETags do not prove identical content "
                    "(multipart uploads, encryption, and checksum modes).",
                    "Do not delete or archive based on ETag match alone.",
                ],
                evidence={"etag": etag, "row_count": len(rows)},
            )
        )
    return groups


def _groups_from_map(
    grouped: dict[Any, list[dict[str, Any]]],
    *,
    confidence: DuplicateConfidence,
    settings: StorageOptimizationSettings,
    note: str,
    min_size_bytes: float | None = None,
) -> list[DuplicateCandidateGroup]:
    results: list[DuplicateCandidateGroup] = []
    for key, rows in grouped.items():
        if len(rows) < settings.duplicate_group_min_size:
            continue
        total = sum(float(row.get("size") or 0) for row in rows)
        if min_size_bytes is not None and total < min_size_bytes:
            continue
        digest = hashlib.sha256(repr(key).encode()).hexdigest()[:12]
        checksum = None
        algo = None
        if isinstance(key, tuple) and confidence == DuplicateConfidence.CHECKSUM_MATCH:
            algo, checksum = key[0], key[1]
        results.append(
            DuplicateCandidateGroup(
                group_id=f"{confidence.value}:{digest}",
                confidence=confidence,
                object_count=len(rows),
                total_bytes=total,
                checksum_algorithm=str(algo) if algo else None,
                checksum_value=str(checksum) if checksum else None,
                sample_keys=[str(row.get("key")) for row in rows[:5] if row.get("key")],
                notes=[note],
                evidence={"group_key": repr(key), "row_count": len(rows)},
            )
        )
    return results
