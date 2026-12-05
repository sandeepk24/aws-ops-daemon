"""Prefer S3 Inventory report metadata over full-bucket scans."""

from __future__ import annotations

import csv
import io
import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import StorageOptimizationSettings
from aws_ops_daemon.storage_opt.api_catalog import assert_storage_opt_operation_allowed
from aws_ops_daemon.storage_opt.models import S3BucketAnalysis
from aws_ops_daemon.storage_opt.query_controls import StorageQueryBudget

LOGGER = logging.getLogger("aws_ops_daemon.storage_opt.s3_inventory")


class S3InventoryCollector:
    """Read inventory configuration and optionally inventory report objects."""

    def __init__(self, settings: StorageOptimizationSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def enrich(
        self,
        *,
        target: SessionTarget,
        analyses: list[S3BucketAnalysis],
        budget: StorageQueryBudget,
    ) -> list[dict[str, Any]]:
        """Return inventory object rows (checksums/metadata) for duplicate analysis."""
        if not self._settings.prefer_s3_inventory:
            budget.notes.append("s3_inventory_disabled")
            return []

        session = self._session_factory.create_target_session(target)
        client = session.client("s3", region_name=target.region)
        rows: list[dict[str, Any]] = []

        for analysis in analyses:
            assert_storage_opt_operation_allowed("s3", "ListBucketInventoryConfigurations")
            try:
                response = client.list_bucket_inventory_configurations(Bucket=analysis.bucket_name) or {}
            except Exception as exc:
                analysis.notes.append(f"inventory_enrich:{type(exc).__name__}")
                continue
            configs = response.get("InventoryConfigurationList") or []
            analysis.inventory_configured = bool(configs)
            if not configs:
                continue

            for config in configs:
                destination = ((config.get("Destination") or {}).get("S3BucketDestination") or {})
                dest_bucket = _bucket_from_arn(destination.get("Bucket"))
                dest_prefix = destination.get("Prefix") or ""
                if not dest_bucket:
                    analysis.notes.append("inventory_destination_missing")
                    continue
                if not self._settings.allow_download_inventory_reports:
                    analysis.notes.append("inventory_report_download_disabled")
                    continue
                report_rows = self._read_latest_report(
                    client=client,
                    destination_bucket=dest_bucket,
                    destination_prefix=dest_prefix,
                    source_bucket=analysis.bucket_name,
                    budget=budget,
                )
                if report_rows:
                    analysis.size_source = "s3_inventory"
                    analysis.object_count = float(len(report_rows))
                    total_bytes = sum(float(r.get("size") or 0) for r in report_rows)
                    analysis.total_bytes = total_bytes
                    class_bytes: dict[str, float] = {}
                    noncurrent = 0.0
                    for row in report_rows:
                        storage_class = str(row.get("storage_class") or "STANDARD")
                        class_bytes[storage_class] = class_bytes.get(storage_class, 0.0) + float(
                            row.get("size") or 0
                        )
                        if row.get("is_latest") is False:
                            noncurrent += float(row.get("size") or 0)
                    analysis.storage_class_bytes = class_bytes
                    analysis.noncurrent_version_bytes = noncurrent
                    analysis.evidence["inventory_rows_sampled"] = len(report_rows)
                    rows.extend(report_rows)
        return rows

    def _read_latest_report(
        self,
        *,
        client: Any,
        destination_bucket: str,
        destination_prefix: str,
        source_bucket: str,
        budget: StorageQueryBudget,
    ) -> list[dict[str, Any]]:
        assert_storage_opt_operation_allowed("s3", "ListObjectsV2")
        prefix = destination_prefix.rstrip("/") + "/"
        try:
            listing = client.list_objects_v2(
                Bucket=destination_bucket,
                Prefix=prefix,
                MaxKeys=max(50, self._settings.max_inventory_report_objects),
            )
        except Exception as exc:
            LOGGER.warning("inventory destination list failed: %s", exc)
            budget.notes.append(f"inventory_dest_list_failed:{type(exc).__name__}")
            return []

        candidates = [
            item
            for item in (listing.get("Contents") or [])
            if str(item.get("Key") or "").endswith((".csv", ".csv.gz", "manifest.json"))
        ]
        if not candidates:
            return []
        candidates.sort(key=lambda item: item.get("LastModified") or 0, reverse=True)

        rows: list[dict[str, Any]] = []
        for item in candidates:
            if not budget.can_read_inventory_report():
                budget.notes.append("inventory_report_budget_exhausted")
                break
            key = item.get("Key")
            if not key:
                continue
            if str(key).endswith("manifest.json"):
                continue
            assert_storage_opt_operation_allowed("s3", "GetObject")
            try:
                obj = client.get_object(Bucket=destination_bucket, Key=key)
                body = obj["Body"].read()
                budget.record_inventory_report()
            except Exception as exc:
                budget.notes.append(f"inventory_get_failed:{type(exc).__name__}")
                continue
            if str(key).endswith(".gz"):
                import gzip

                try:
                    body = gzip.decompress(body)
                except OSError:
                    continue
            parsed = _parse_inventory_csv(body, source_bucket=source_bucket)
            rows.extend(parsed)
            if len(rows) >= 5000:
                break
        return rows


def _parse_inventory_csv(body: bytes, *, source_bucket: str) -> list[dict[str, Any]]:
    text = body.decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(text))
    rows: list[dict[str, Any]] = []
    for raw in reader:
        if not raw:
            continue
        # Inventory CSV columns vary; handle common bucket,key,size,etag,storage class forms.
        if raw[0].lower() in {"bucket", "bucketname"}:
            continue
        bucket = raw[0] if len(raw) > 0 else source_bucket
        key = raw[1] if len(raw) > 1 else None
        size = _as_float(raw[2]) if len(raw) > 2 else None
        etag = raw[3].strip('"') if len(raw) > 3 else None
        storage_class = raw[4] if len(raw) > 4 else None
        checksum = None
        checksum_algo = None
        is_latest = True
        # Optional extended columns often include is_latest / checksum fields.
        for cell in raw[5:]:
            lowered = cell.lower()
            if lowered in {"true", "false"} and "is_latest" not in (checksum_algo or ""):
                is_latest = lowered == "true"
            if cell.startswith("CRC") or cell.startswith("SHA") or cell.startswith("MD5"):
                checksum_algo = cell.split(":")[0] if ":" in cell else cell
            elif len(cell) >= 16 and all(ch in "0123456789abcdefABCDEF" for ch in cell.replace("-", "")):
                checksum = cell
        if not key:
            continue
        rows.append(
            {
                "bucket": bucket or source_bucket,
                "key": key,
                "size": size,
                "etag": etag,
                "storage_class": storage_class,
                "checksum": checksum,
                "checksum_algorithm": checksum_algo,
                "is_latest": is_latest,
                "source": "s3_inventory",
            }
        )
    return rows


def _bucket_from_arn(value: str | None) -> str | None:
    if not value:
        return None
    if value.startswith("arn:aws:s3:::"):
        return value.split(":::", 1)[1]
    return value


def _as_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
