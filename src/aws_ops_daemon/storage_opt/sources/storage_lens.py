"""Discover Storage Lens coverage for AI-related buckets."""

from __future__ import annotations

import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import StorageOptimizationSettings
from aws_ops_daemon.storage_opt.api_catalog import assert_storage_opt_operation_allowed
from aws_ops_daemon.storage_opt.models import S3BucketAnalysis
from aws_ops_daemon.storage_opt.query_controls import StorageQueryBudget

LOGGER = logging.getLogger("aws_ops_daemon.storage_opt.storage_lens")


class StorageLensCollector:
    def __init__(self, settings: StorageOptimizationSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def enrich(
        self,
        *,
        target: SessionTarget,
        analyses: list[S3BucketAnalysis],
        budget: StorageQueryBudget,
    ) -> None:
        if not self._settings.prefer_storage_lens:
            budget.notes.append("storage_lens_disabled")
            return
        assert_storage_opt_operation_allowed("s3control", "ListStorageLensConfigurations")
        session = self._session_factory.create_target_session(target)
        client = session.client("s3control", region_name=target.region)
        account_id = target.account.account_id

        try:
            configs = _list_storage_lens(client, account_id)
        except Exception as exc:
            LOGGER.warning("ListStorageLensConfigurations failed: %s", exc)
            budget.notes.append(f"storage_lens_list_failed:{type(exc).__name__}")
            for analysis in analyses:
                analysis.storage_lens_covered = None
            return

        covered_buckets: set[str] | None = None
        account_level = False
        for summary in configs:
            config_id = summary.get("Id")
            if not config_id:
                continue
            assert_storage_opt_operation_allowed("s3control", "GetStorageLensConfiguration")
            try:
                detail = client.get_storage_lens_configuration(
                    ConfigId=config_id,
                    AccountId=account_id,
                )
            except Exception as exc:
                budget.notes.append(f"storage_lens_get_failed:{config_id}:{type(exc).__name__}")
                continue
            configuration = (detail.get("StorageLensConfiguration") or {})
            include = ((configuration.get("AccountLevel") or {}).get("BucketLevel")) is not None
            if include:
                account_level = True
            selections = configuration.get("Include") or {}
            buckets = selections.get("Buckets") or []
            for arn in buckets:
                name = str(arn).split(":::", 1)[-1] if ":::" in str(arn) else str(arn)
                if covered_buckets is None:
                    covered_buckets = set()
                covered_buckets.add(name)

        for analysis in analyses:
            if account_level:
                analysis.storage_lens_covered = True
                analysis.notes.append("storage_lens_account_level_coverage")
            elif covered_buckets is not None:
                analysis.storage_lens_covered = analysis.bucket_name in covered_buckets
            else:
                analysis.storage_lens_covered = False if configs else None
                if not configs:
                    analysis.notes.append("no_storage_lens_configurations")


def _list_storage_lens(client: Any, account_id: str) -> list[dict[str, Any]]:
    configs: list[dict[str, Any]] = []
    token = None
    while True:
        kwargs: dict[str, Any] = {"AccountId": account_id}
        if token:
            kwargs["NextToken"] = token
        response = client.list_storage_lens_configurations(**kwargs)
        configs.extend(response.get("StorageLensConfigurationList") or [])
        token = response.get("NextToken")
        if not token:
            break
    return configs
