"""Approved S3 destination collector for Bedrock invocation logs."""

from __future__ import annotations

import gzip
import json
import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import PromptAnalyticsSettings, PromptS3Destination
from aws_ops_daemon.prompts.api_catalog import assert_prompts_operation_allowed
from aws_ops_daemon.prompts.destinations import assert_s3_destination_approved
from aws_ops_daemon.prompts.fingerprint import HmacFingerprinter
from aws_ops_daemon.prompts.models import LogSourceKind, NormalizedInvocationRecord
from aws_ops_daemon.prompts.parsing import parse_invocation_log_event
from aws_ops_daemon.prompts.query_controls import PromptQueryBudget

LOGGER = logging.getLogger("aws_ops_daemon.prompts.s3_logs")


class S3InvocationLogSource:
    def __init__(
        self,
        settings: PromptAnalyticsSettings,
        session_factory: AwsSessionFactory,
        fingerprinter: HmacFingerprinter,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._fingerprinter = fingerprinter

    def collect(
        self,
        *,
        target: SessionTarget,
        destinations: list[PromptS3Destination],
        budget: PromptQueryBudget,
    ) -> list[NormalizedInvocationRecord]:
        if not self._settings.s3_logs_enabled or not destinations:
            return []
        assert_prompts_operation_allowed("s3", "ListObjectsV2")
        assert_prompts_operation_allowed("s3", "GetObject")

        records: list[NormalizedInvocationRecord] = []
        for dest in destinations:
            budget.sources_configured += 1
            region = dest.region or target.region
            session = self._session_factory.create_target_session(
                SessionTarget(account=target.account, region=region)
            )
            client = session.client("s3", region_name=region)
            try:
                objects = self._list_objects(client, dest, budget)
            except Exception as exc:
                LOGGER.warning("ListObjectsV2 failed for s3://%s: %s", dest.bucket, exc)
                budget.notes.append(f"s3_list_failed:{dest.bucket}:{type(exc).__name__}")
                continue
            if not objects:
                budget.sources_missing_logs += 1
                budget.notes.append(f"s3_empty:{dest.bucket}/{dest.key_prefix}")
                continue
            for obj in objects:
                key = str(obj.get("Key") or "")
                if not key or key.endswith("/"):
                    continue
                try:
                    assert_s3_destination_approved(dest.bucket, key, destinations)
                except PermissionError:
                    budget.denied_s3_destinations += 1
                    budget.notes.append(f"s3_denied:{dest.bucket}/{key}")
                    continue
                if not budget.accept_s3_object():
                    budget.notes.append("s3 object budget exhausted")
                    break
                try:
                    body = self._get_object_text(client, dest.bucket, key, budget)
                except Exception as exc:
                    LOGGER.warning("GetObject failed for s3://%s/%s: %s", dest.bucket, key, exc)
                    budget.notes.append(f"s3_get_failed:{key}:{type(exc).__name__}")
                    continue
                for payload in _iter_json_records(body):
                    if not budget.accept_event():
                        budget.notes.append("log event budget exhausted while reading s3")
                        break
                    records.append(
                        parse_invocation_log_event(
                            payload,
                            settings=self._settings,
                            fingerprinter=self._fingerprinter,
                            source_kind=LogSourceKind.S3,
                            source_location=f"s3://{dest.bucket}/{key}",
                        )
                    )
                if budget.events_truncated or budget.s3_objects_truncated:
                    break
        return records

    def _list_objects(
        self,
        client: Any,
        dest: PromptS3Destination,
        budget: PromptQueryBudget,
    ) -> list[dict[str, Any]]:
        objects: list[dict[str, Any]] = []
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {
                "Bucket": dest.bucket,
                "Prefix": dest.key_prefix or "",
                "MaxKeys": min(1000, self._settings.max_s3_objects_per_run),
            }
            if token:
                kwargs["ContinuationToken"] = token
            budget.s3_list_calls += 1
            response = client.list_objects_v2(**kwargs)
            objects.extend(response.get("Contents") or [])
            if not response.get("IsTruncated"):
                break
            token = response.get("NextContinuationToken")
            if not token:
                break
            if len(objects) >= self._settings.max_s3_objects_per_run:
                break
        # Prefer newest objects first within the run budget.
        objects.sort(key=lambda item: item.get("LastModified") or 0, reverse=True)
        return objects[: self._settings.max_s3_objects_per_run]

    def _get_object_text(
        self,
        client: Any,
        bucket: str,
        key: str,
        budget: PromptQueryBudget,
    ) -> str:
        budget.s3_get_calls += 1
        response = client.get_object(Bucket=bucket, Key=key)
        raw = response["Body"].read()
        if key.endswith(".gz") or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return raw.decode("utf-8", errors="replace")


def _iter_json_records(body: str) -> list[dict[str, Any]]:
    body = body.strip()
    if not body:
        return []
    # JSON array
    if body.startswith("["):
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return []
        return [item for item in payload if isinstance(item, dict)]
    # Single object
    if body.startswith("{"):
        # Could be NDJSON or one object.
        lines = body.splitlines()
        if len(lines) == 1:
            try:
                item = json.loads(body)
            except json.JSONDecodeError:
                return []
            return [item] if isinstance(item, dict) else []
        records: list[dict[str, Any]] = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                records.append(item)
        return records
    # NDJSON fallback
    records = []
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            records.append(item)
    return records
