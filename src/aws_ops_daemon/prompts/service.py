"""Prompt analytics orchestration over Bedrock invocation logs."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from aws_ops_daemon.aws.guards import ensure_read_only
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.finops.pricing.catalog import PricingCatalog
from aws_ops_daemon.inventory.concurrency import run_bounded
from aws_ops_daemon.prompts.analytics import analyze_invocation_records
from aws_ops_daemon.prompts.api_catalog import validate_prompts_api_catalog
from aws_ops_daemon.prompts.costing import attach_invocation_cost_estimates
from aws_ops_daemon.prompts.destinations import resolve_destinations
from aws_ops_daemon.prompts.fingerprint import HmacFingerprinter
from aws_ops_daemon.prompts.models import (
    CoverageReport,
    NormalizedInvocationRecord,
    PromptAnalyticsSnapshot,
)
from aws_ops_daemon.prompts.query_controls import PromptQueryBudget, resolve_prompt_window
from aws_ops_daemon.prompts.redaction import install_prompt_log_filter
from aws_ops_daemon.prompts.repository import PromptAnalyticsRepository
from aws_ops_daemon.prompts.sources.cloudwatch_logs import CloudWatchInvocationLogSource
from aws_ops_daemon.prompts.sources.s3_logs import S3InvocationLogSource
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.prompts")
install_prompt_log_filter()


class PromptAnalyticsService:
    """Collect, normalize, and analyze Bedrock invocation logs securely."""

    def __init__(
        self,
        config: AppConfig,
        session_factory: AwsSessionFactory | None = None,
        repository: PromptAnalyticsRepository | None = None,
        pricing_catalog: PricingCatalog | None = None,
    ) -> None:
        self._config = config
        self._session_factory = session_factory or AwsSessionFactory()
        self._repository = repository or PromptAnalyticsRepository(config.storage.sqlite_path)
        self._pricing_catalog = pricing_catalog

    def analyze(
        self,
        *,
        persist: bool = True,
        synthetic_records: list[NormalizedInvocationRecord] | None = None,
        pricing_catalog: PricingCatalog | None = None,
    ) -> PromptAnalyticsSnapshot:
        ensure_read_only(self._config)
        if not self._config.features.prompt_analytics:
            return PromptAnalyticsSnapshot(
                snapshot_id=str(uuid.uuid4()),
                state=MissingDataState.MISSING,
                summary="prompt_analytics feature flag is disabled",
            )
        validate_prompts_api_catalog()
        self._repository.initialize()
        fingerprinter = HmacFingerprinter.from_settings(self._config.prompts)

        records: list[NormalizedInvocationRecord] = list(synthetic_records or [])
        errors: list[str] = []
        coverage = CoverageReport()
        budgets: list[PromptQueryBudget] = []

        if synthetic_records is None:
            targets = [
                SessionTarget(account=account, region=region)
                for account in self._config.aws.accounts
                if account.enabled
                for region in account.regions
            ]
            lookback = self._config.aws.collection.default_lookback_hours
            cw_source = CloudWatchInvocationLogSource(
                self._config.prompts, self._session_factory, fingerprinter
            )
            s3_source = S3InvocationLogSource(
                self._config.prompts, self._session_factory, fingerprinter
            )

            def _collect_target(target: SessionTarget) -> dict[str, object]:
                watermark = self._repository.get_watermark(
                    target.account.account_id, target.region
                )
                start, end, incremental = resolve_prompt_window(
                    self._config.prompts,
                    lookback_hours=lookback,
                    watermark=watermark,
                )
                budget = PromptQueryBudget(
                    settings=self._config.prompts,
                    window_start=start,
                    window_end=end,
                    incremental=incremental,
                )
                result: dict[str, object] = {
                    "target": target,
                    "budget": budget,
                    "records": [],
                    "error": None,
                }
                try:
                    destinations = resolve_destinations(
                        self._config.prompts, self._session_factory, target
                    )
                    budget.notes.extend(destinations.notes)
                    collected: list[NormalizedInvocationRecord] = []
                    collected.extend(
                        cw_source.collect(
                            target=target,
                            log_groups=destinations.log_groups,
                            budget=budget,
                        )
                    )
                    collected.extend(
                        s3_source.collect(
                            target=target,
                            destinations=destinations.s3_destinations,
                            budget=budget,
                        )
                    )
                    result["records"] = collected
                except Exception as exc:
                    LOGGER.exception(
                        "prompt analytics collection failed for %s/%s",
                        target.account.account_id,
                        target.region,
                    )
                    result["error"] = (
                        f"{target.account.account_id}/{target.region}:"
                        f"{type(exc).__name__}:{exc}"
                    )
                return result

            if targets:
                collected = run_bounded(
                    targets,
                    _collect_target,
                    max_workers=min(
                        self._config.aws.collection.max_parallel_accounts
                        * self._config.aws.collection.max_parallel_regions,
                        max(1, len(targets)),
                    ),
                )
                for item in collected:
                    budget = item["budget"]
                    assert isinstance(budget, PromptQueryBudget)
                    budgets.append(budget)
                    if item["error"]:
                        errors.append(str(item["error"]))
                    records.extend(item["records"])  # type: ignore[arg-type]
                    target = item["target"]
                    assert isinstance(target, SessionTarget)
                    if persist and item["error"] is None:
                        self._repository.set_watermark(
                            target.account.account_id,
                            target.region,
                            budget.window_end,
                        )

        for budget in budgets:
            coverage.sources_configured += budget.sources_configured
            coverage.sources_missing_logs += budget.sources_missing_logs
            coverage.denied_s3_destinations += budget.denied_s3_destinations
            coverage.notes.extend(budget.notes)

        catalog = pricing_catalog if pricing_catalog is not None else self._pricing_catalog
        if self._config.prompts.attach_pricing_estimates and catalog is not None:
            records = attach_invocation_cost_estimates(
                records,
                catalog,
                default_region=self._config.aws.default_region,
            )

        analyzed = analyze_invocation_records(
            records, self._config.prompts, coverage_seed=coverage
        )
        coverage_report = analyzed["coverage"]
        assert isinstance(coverage_report, CoverageReport)

        metrics = dict(analyzed.get("snapshot_metrics") or {})  # type: ignore[arg-type]
        metrics.setdefault("records_parsed", float(len(records)))
        metrics.setdefault(
            "persist_raw_content", 1.0 if self._config.prompts.persist_raw_content else 0.0
        )

        state = _snapshot_state(records, errors)
        summary = (
            f"Prompt analytics snapshot with {len(records)} invocation records, "
            f"{len(analyzed['expensive_prompts'])} expensive-prompt findings, "
            f"{len(analyzed['expensive_users'])} expensive-user findings, "
            f"{len(analyzed['expensive_applications'])} expensive-application findings, "
            f"{len(analyzed['duplicates'])} duplicate/prefix findings, "
            f"{len(analyzed['optimization_recommendations'])} optimization recommendations. "
            "Raw prompts are not persisted by default. Analysis is deterministic (no LLM)."
        )
        if errors:
            summary += f" Partial failures: {len(errors)}."

        labels = {
            "analysis_mode": "metadata_default",
            "content_inspection": (
                "authorized_redacted"
                if self._config.prompts.allow_content_inspection
                else "disabled"
            ),
            "identity_policy": "no_shared_role_user_inference",
            "pricing_estimates": (
                "attached" if catalog is not None and self._config.prompts.attach_pricing_estimates else "skipped"
            ),
        }

        snapshot = PromptAnalyticsSnapshot(
            snapshot_id=str(uuid.uuid4()),
            created_at=datetime.now(UTC),
            state=state,
            records=records,
            expensive_prompts=analyzed["expensive_prompts"],  # type: ignore[arg-type]
            top_spenders=analyzed["top_spenders"],  # type: ignore[arg-type]
            expensive_users=analyzed["expensive_users"],  # type: ignore[arg-type]
            expensive_applications=analyzed["expensive_applications"],  # type: ignore[arg-type]
            growth_findings=analyzed["growth_findings"],  # type: ignore[arg-type]
            duplicates=analyzed["duplicates"],  # type: ignore[arg-type]
            context_bloat=analyzed["context_bloat"],  # type: ignore[arg-type]
            correlations=analyzed["correlations"],  # type: ignore[arg-type]
            optimization_recommendations=analyzed["optimization_recommendations"],  # type: ignore[arg-type]
            distributions=analyzed["distributions"],  # type: ignore[arg-type]
            coverage=coverage_report,
            metrics=metrics,
            labels=labels,
            summary=summary,
            errors=errors,
        )
        if persist:
            self._repository.save_snapshot(snapshot)
        return snapshot


def _snapshot_state(
    records: list[NormalizedInvocationRecord],
    errors: list[str],
) -> MissingDataState:
    if records and not errors:
        return MissingDataState.AVAILABLE
    if records and errors:
        return MissingDataState.PARTIAL
    if errors:
        return MissingDataState.ERROR
    return MissingDataState.MISSING
