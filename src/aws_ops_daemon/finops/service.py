"""Bedrock FinOps orchestration service."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime, timedelta

from aws_ops_daemon.aws.guards import ensure_read_only
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.finops.anomalies import detect_cost_anomalies
from aws_ops_daemon.finops.api_catalog import validate_finops_api_catalog
from aws_ops_daemon.finops.attribution import prevent_double_counting, sum_by_basis, sum_by_category
from aws_ops_daemon.finops.dimensional_metrics import (
    cost_per_invocation_metrics,
    dimensional_label_report,
    dimensional_spend_metrics,
)
from aws_ops_daemon.finops.forecasts import (
    build_forecasts_from_ce,
    cost_per_successful_request,
    historical_trend_metrics,
)
from aws_ops_daemon.finops.growth import cost_growth_decomposition
from aws_ops_daemon.finops.model_tiers import model_spend_metrics, top_model_id
from aws_ops_daemon.finops.models import (
    CostBasis,
    CostEvidenceSource,
    CostLineItem,
    FinOpsSnapshot,
    InvocationCostEstimate,
)
from aws_ops_daemon.finops.pricing.aws_pricing_client import AwsPricingCatalogClient
from aws_ops_daemon.finops.pricing.semantics import estimate_invocation_cost
from aws_ops_daemon.finops.reconciliation import reconcile_estimates_to_actuals
from aws_ops_daemon.finops.repository import FinOpsRepository
from aws_ops_daemon.finops.sources.cost_explorer import CostExplorerSource
from aws_ops_daemon.finops.sources.cur_athena import CurAthenaSource
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.finops")


class BedrockFinOpsService:
    """Collect, attribute, reconcile, and analyze Bedrock costs."""

    def __init__(
        self,
        config: AppConfig,
        session_factory: AwsSessionFactory | None = None,
        repository: FinOpsRepository | None = None,
    ) -> None:
        self._config = config
        self._session_factory = session_factory or AwsSessionFactory()
        self._repository = repository or FinOpsRepository(config.storage.sqlite_path)

    def analyze(
        self,
        *,
        persist: bool = True,
        invocation_estimates: list[InvocationCostEstimate] | None = None,
        successful_requests: float | None = None,
        provisioned_utilization: dict[str, float] | None = None,
    ) -> FinOpsSnapshot:
        ensure_read_only(self._config)
        if not self._config.features.bedrock_finops:
            return FinOpsSnapshot(
                snapshot_id=str(uuid.uuid4()),
                state=MissingDataState.MISSING,
                summary="bedrock_finops feature flag is disabled",
            )
        validate_finops_api_catalog()
        self._repository.initialize()

        management = self._management_target()
        end = date.today()
        start = end - timedelta(days=max(7, self._config.aws.collection.default_lookback_hours // 24))

        line_items: list[CostLineItem] = []
        errors: list[str] = []

        ce = CostExplorerSource(self._config.finops, self._session_factory, management)
        try:
            line_items.extend(ce.collect(start=start, end=end))
        except Exception as exc:
            errors.append(f"cost_explorer:{type(exc).__name__}:{exc}")
            LOGGER.exception("Cost Explorer collection failed")

        cur = CurAthenaSource(self._config.finops, self._session_factory, management)
        try:
            line_items.extend(cur.collect(start=start, end=end))
        except Exception as exc:
            errors.append(f"cur_athena:{type(exc).__name__}:{exc}")
            LOGGER.exception("CUR Athena collection failed")

        pricing_client = AwsPricingCatalogClient(self._config.finops, self._session_factory, management)
        try:
            from aws_ops_daemon.finops.pricing.catalog import mark_stale_rates_missing

            catalog = mark_stale_rates_missing(
                pricing_client.fetch_catalog(),
                max_age_hours=self._config.finops.pricing_max_age_hours,
            )
        except Exception as exc:
            errors.append(f"pricing:{type(exc).__name__}:{exc}")
            LOGGER.exception("Pricing catalog fetch failed")
            from aws_ops_daemon.finops.pricing.catalog import PricingCatalog

            catalog = PricingCatalog(
                catalog_version="unavailable",
                rates=[],
                state=MissingDataState.ERROR,
                notes=str(exc),
            )

        # Optional estimated rows supplied by invocation/AgentCore pipelines.
        estimates = list(invocation_estimates or [])
        # Convert estimate objects that arrived as line items back out is unnecessary;
        # keep estimates separate so they cannot be double-counted as actuals.
        for estimate in estimates:
            if estimate.evidence_source not in {
                CostEvidenceSource.INVOCATION_ESTIMATE,
                CostEvidenceSource.AGENTCORE_SPAN_ESTIMATE,
            }:
                estimate.evidence_source = CostEvidenceSource.INVOCATION_ESTIMATE

        deduped, dedup_report = prevent_double_counting(line_items)
        reconciliations = reconcile_estimates_to_actuals(deduped, estimates)
        anomalies = detect_cost_anomalies(
            deduped,
            self._config.finops,
            provisioned_utilization=provisioned_utilization,
        )

        forecast_points = []
        try:
            forecast_end = end + timedelta(days=30 * self._config.finops.forecast_months)
            forecast_points = build_forecasts_from_ce(
                ce.forecast_monthly(start=end, end=forecast_end)
            )
        except Exception as exc:
            errors.append(f"forecast:{type(exc).__name__}:{exc}")
            forecast_points = build_forecasts_from_ce(None)

        actual_total = sum(
            item.amount_usd
            for item in deduped
            if item.basis in {CostBasis.ACTUAL, CostBasis.ALLOCATED}
        )
        estimate_total = sum(e.estimated_usd or 0.0 for e in estimates if e.estimated_usd is not None)
        metrics = {
            **{f"basis_{k}_usd": v for k, v in sum_by_basis(deduped).items()},
            **{
                f"category_{k}_usd": v
                for k, v in sum_by_category(
                    deduped, basis=None
                ).items()
            },
            **historical_trend_metrics(deduped),
            **cost_growth_decomposition(deduped),
            **dimensional_spend_metrics(deduped),
            **model_spend_metrics(deduped, self._config.finops),
            **cost_per_invocation_metrics(deduped),
            **cost_per_successful_request(
                actual_usd=actual_total,
                successful_requests=successful_requests,
            ),
            "actual_total_usd": actual_total,
            "estimated_invocation_total_usd": estimate_total,
            "estimate_rows": float(len(estimates)),
            "anomaly_count": float(len(anomalies)),
            "reconciliation_rows": float(len(reconciliations)),
            "pricing_verified_rates": float(
                sum(1 for rate in catalog.rates if rate.availability.value == "verified")
            ),
            "pricing_missing_rates": float(
                sum(1 for rate in catalog.rates if rate.availability.value == "missing")
            ),
            "pricing_catalog_version_len": float(len(catalog.catalog_version or "")),
        }
        # Category totals above may mix bases; also publish actual-only category split.
        for key, value in sum_by_category(deduped, basis=CostBasis.ACTUAL).items():
            metrics[f"actual_category_{key}_usd"] = value
        for key, value in sum_by_category(deduped, basis=CostBasis.ALLOCATED).items():
            metrics[f"allocated_category_{key}_usd"] = value
        for key, value in sum_by_category(deduped, basis=CostBasis.UNATTRIBUTED).items():
            metrics[f"unattributed_category_{key}_usd"] = value
        for key, value in sum_by_category(deduped, basis=CostBasis.ESTIMATED).items():
            metrics[f"estimated_category_{key}_usd"] = value

        # Token component totals from verified invocation estimates (never invented).
        for field, metric_key in (
            ("input_cost_usd", "estimated_input_token_spend_usd"),
            ("output_cost_usd", "estimated_output_token_spend_usd"),
            ("cache_read_cost_usd", "estimated_cache_read_spend_usd"),
            ("cache_write_cost_usd", "estimated_cache_write_spend_usd"),
        ):
            values = [
                getattr(est, field)
                for est in estimates
                if getattr(est, field) is not None
            ]
            if values:
                metrics[metric_key] = float(sum(values))

        state = _snapshot_state(deduped, errors, catalog.state)
        summary = (
            f"Bedrock FinOps snapshot with {len(deduped)} cost rows, "
            f"{len(anomalies)} anomalies, actual=${actual_total:.2f}. "
            f"Dedup rule: {dedup_report.get('rule')}"
        )
        if errors:
            summary += f" Partial failures: {len(errors)}."

        labels = dimensional_label_report(deduped)
        labels["top_model_id"] = top_model_id(deduped)
        labels["pricing_catalog_version"] = catalog.catalog_version

        snapshot = FinOpsSnapshot(
            snapshot_id=str(uuid.uuid4()),
            created_at=datetime.now(UTC),
            state=state,
            line_items=deduped,
            price_rates=catalog.rates,
            estimates=estimates,
            reconciliations=reconciliations,
            anomalies=anomalies,
            forecasts=forecast_points,
            metrics={k: v for k, v in metrics.items() if v == v},  # drop NaN
            summary=summary,
            dedup_report={**dedup_report, "errors": errors, "labels": labels},
        )
        if persist:
            self._repository.save_snapshot(snapshot)
        return snapshot

    def estimate_invocation(
        self,
        *,
        model_id: str,
        region: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        inference_tier: str | None = None,
    ) -> InvocationCostEstimate:
        management = self._management_target()
        catalog = AwsPricingCatalogClient(
            self._config.finops,
            self._session_factory,
            management,
        ).fetch_catalog()
        from aws_ops_daemon.finops.pricing.catalog import mark_stale_rates_missing

        catalog = mark_stale_rates_missing(
            catalog, max_age_hours=self._config.finops.pricing_max_age_hours
        )
        return estimate_invocation_cost(
            catalog,
            model_id=model_id,
            region=region,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_write_tokens=cache_write_tokens,
            inference_tier=inference_tier,
        )

    def _management_target(self) -> SessionTarget:
        account = next(account for account in self._config.aws.accounts if account.enabled)
        return SessionTarget(account=account, region=self._config.aws.default_region)


def _snapshot_state(items, errors, catalog_state: MissingDataState) -> MissingDataState:
    if items and not errors and catalog_state in {MissingDataState.AVAILABLE, MissingDataState.PARTIAL}:
        return MissingDataState.AVAILABLE if catalog_state == MissingDataState.AVAILABLE else MissingDataState.PARTIAL
    if items and errors:
        return MissingDataState.PARTIAL
    if items:
        return MissingDataState.PARTIAL
    if errors:
        return MissingDataState.ERROR
    return MissingDataState.MISSING
