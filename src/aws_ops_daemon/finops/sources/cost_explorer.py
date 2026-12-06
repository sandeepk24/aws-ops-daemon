"""AWS Cost Explorer collector for Bedrock-related spend."""

from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, timedelta
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import FinOpsSettings
from aws_ops_daemon.finops.api_catalog import assert_finops_operation_allowed
from aws_ops_daemon.finops.models import (
    AggregationPeriod,
    CostBasis,
    CostCategory,
    CostEvidenceSource,
    CostLineItem,
)
from aws_ops_daemon.finops.attribution import categorize_usage
from aws_ops_daemon.finops.usage_classify import enrich_line_classification, model_from_usage_type

LOGGER = logging.getLogger("aws_ops_daemon.finops.ce")


class CostExplorerBudgetExceeded(RuntimeError):
    """Raised when GetCostAndUsage would exceed the configured request budget."""


class CostExplorerSource:
    """Collect daily/monthly Bedrock costs from Cost Explorer."""

    def __init__(
        self,
        settings: FinOpsSettings,
        session_factory: AwsSessionFactory,
        management_target: SessionTarget,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._management_target = management_target
        self._ce_requests = 0

    def collect(
        self,
        *,
        start: date,
        end: date,
    ) -> list[CostLineItem]:
        if not self._settings.cost_explorer_enabled:
            return []
        assert_finops_operation_allowed("ce", "GetCostAndUsage")
        self._ce_requests = 0
        # Cost Explorer is a global endpoint commonly accessed via us-east-1.
        session = self._session_factory.create_target_session(
            SessionTarget(account=self._management_target.account, region="us-east-1")
        )
        client = session.client("ce", region_name="us-east-1")
        items: list[CostLineItem] = []
        for granularity in self._settings.granularities:
            period = AggregationPeriod(granularity) if granularity in AggregationPeriod.__members__ else AggregationPeriod.DAILY
            items.extend(self._collect_granularity(client, start, end, period))
            items.extend(self._collect_tag_allocations(client, start, end, period))
        # Derive weekly rollups from daily actuals without a second CE call.
        items.extend(_weekly_from_daily(items))
        return items

    def _consume_ce_request(self) -> None:
        limit = self._settings.max_cost_explorer_requests_per_run
        if self._ce_requests >= limit:
            raise CostExplorerBudgetExceeded(
                f"Cost Explorer request budget exhausted ({limit} max GetCostAndUsage calls)"
            )
        self._ce_requests += 1

    def forecast_monthly(self, *, start: date, end: date) -> dict[str, Any]:
        assert_finops_operation_allowed("ce", "GetCostForecast")
        session = self._session_factory.create_target_session(
            SessionTarget(account=self._management_target.account, region="us-east-1")
        )
        client = session.client("ce", region_name="us-east-1")
        return client.get_cost_forecast(
            TimePeriod={"Start": start.isoformat(), "End": end.isoformat()},
            Metric="UNBLENDED_COST",
            Granularity="MONTHLY",
            Filter=_bedrock_filter(self._settings),
            PredictionIntervalLevel=80,
        )

    def _collect_granularity(
        self,
        client: Any,
        start: date,
        end: date,
        period: AggregationPeriod,
    ) -> list[CostLineItem]:
        items: list[CostLineItem] = []
        for group_by in _group_by_sets(self._settings):
            token: str | None = None
            while True:
                kwargs: dict[str, Any] = {
                    "TimePeriod": {"Start": start.isoformat(), "End": end.isoformat()},
                    "Granularity": period.value if period != AggregationPeriod.WEEKLY else "DAILY",
                    "Metrics": ["UnblendedCost", "UsageQuantity"],
                    "Filter": _bedrock_filter(self._settings),
                    "GroupBy": group_by,
                }
                if token:
                    kwargs["NextPageToken"] = token
                self._consume_ce_request()
                response = client.get_cost_and_usage(**kwargs)
                items.extend(_parse_ce_results(response, period, CostEvidenceSource.COST_EXPLORER))
                token = response.get("NextPageToken")
                if not token:
                    break
        return items

    def _collect_tag_allocations(
        self,
        client: Any,
        start: date,
        end: date,
        period: AggregationPeriod,
    ) -> list[CostLineItem]:
        items: list[CostLineItem] = []
        for tag_key in self._settings.cost_allocation_tag_keys:
            token: str | None = None
            while True:
                kwargs: dict[str, Any] = {
                    "TimePeriod": {"Start": start.isoformat(), "End": end.isoformat()},
                    "Granularity": period.value if period != AggregationPeriod.WEEKLY else "DAILY",
                    "Metrics": ["UnblendedCost", "UsageQuantity"],
                    "Filter": _bedrock_filter(self._settings),
                    "GroupBy": [{"Type": "TAG", "Key": tag_key}],
                }
                if token:
                    kwargs["NextPageToken"] = token
                try:
                    self._consume_ce_request()
                    response = client.get_cost_and_usage(**kwargs)
                except CostExplorerBudgetExceeded:
                    raise
                except Exception as exc:
                    LOGGER.warning("CE tag group-by failed", extra={"tag": tag_key, "error": str(exc)})
                    break
                for item in _parse_ce_results(response, period, CostEvidenceSource.COST_EXPLORER):
                    tag_value = item.attributes.get("group_keys", [""])[0] if item.attributes.get("group_keys") else None
                    # CE returns "TagKey$Value" style keys for TAG group-by.
                    parsed_value = None
                    if tag_value and "$" in str(tag_value):
                        parsed_value = str(tag_value).split("$", 1)[1] or None
                    item.cost_allocation_tags = {tag_key: parsed_value or "unattributed"}
                    item.application = parsed_value if tag_key.lower() in {"application", "app"} else item.application
                    item.basis = CostBasis.ALLOCATED if parsed_value else CostBasis.UNATTRIBUTED
                    items.append(item)
                token = response.get("NextPageToken")
                if not token:
                    break
        return items


def _bedrock_filter(settings: FinOpsSettings) -> dict[str, Any]:
    return {
        "Dimensions": {
            "Key": "SERVICE",
            "Values": settings.bedrock_service_filter_values,
            "MatchOptions": ["EQUALS"],
        }
    }


def _group_by_sets(settings: FinOpsSettings) -> list[list[dict[str, str]]]:
    # CE allows at most two GroupBy clauses per request.
    dims = settings.group_by_dimensions
    pairs: list[list[dict[str, str]]] = []
    if len(dims) == 1:
        pairs.append([{"Type": "DIMENSION", "Key": dims[0]}])
    else:
        for index in range(0, len(dims), 2):
            chunk = dims[index : index + 2]
            pairs.append([{"Type": "DIMENSION", "Key": key} for key in chunk])
    # Always include a USAGE_TYPE + OPERATION pairing for category attribution.
    pairs.append(
        [
            {"Type": "DIMENSION", "Key": "USAGE_TYPE"},
            {"Type": "DIMENSION", "Key": "OPERATION"},
        ]
    )
    return pairs


def _parse_ce_results(
    response: dict[str, Any],
    period: AggregationPeriod,
    source: CostEvidenceSource,
) -> list[CostLineItem]:
    items: list[CostLineItem] = []
    for result in response.get("ResultsByTime") or []:
        period_start = date.fromisoformat(result["TimePeriod"]["Start"])
        period_end = date.fromisoformat(result["TimePeriod"]["End"])
        for group in result.get("Groups") or []:
            keys = group.get("Keys") or []
            metrics = group.get("Metrics") or {}
            amount = float((metrics.get("UnblendedCost") or {}).get("Amount") or 0.0)
            usage = (metrics.get("UsageQuantity") or {}).get("Amount")
            usage_unit = (metrics.get("UsageQuantity") or {}).get("Unit")
            dims = _map_keys_to_dimensions(keys, response.get("GroupDefinitions") or [])
            usage_type = dims.get("USAGE_TYPE")
            operation = dims.get("OPERATION")
            category = categorize_usage(usage_type=usage_type, operation=operation)
            raw_model = dims.get("RESOURCE_ID") or model_from_usage_type(usage_type)
            usage_mode, token_kind, model = enrich_line_classification(
                usage_type=usage_type,
                operation=operation,
                category=category,
                model=raw_model,
            )
            # CE does not expose inference profile as a first-class dimension.
            inference_profile = dims.get("INFERENCE_PROFILE") or None
            line_id = _line_id(source, period, period_start, keys)
            items.append(
                CostLineItem(
                    line_id=line_id,
                    period=period if period != AggregationPeriod.WEEKLY else AggregationPeriod.DAILY,
                    period_start=period_start,
                    period_end=period_end,
                    account_id=dims.get("LINKED_ACCOUNT"),
                    region=dims.get("REGION"),
                    model=model,
                    usage_type=usage_type,
                    operation=operation,
                    inference_profile=inference_profile,
                    category=category,
                    usage_mode=usage_mode,
                    token_kind=token_kind,
                    basis=CostBasis.ACTUAL,
                    evidence_source=source,
                    amount_usd=amount,
                    usage_quantity=float(usage) if usage is not None else None,
                    usage_unit=usage_unit,
                    attributes={"group_keys": keys},
                )
            )
        # Totals without groups still matter as unattributed actuals when present.
        total = result.get("Total") or {}
        if total and not (result.get("Groups") or []):
            amount = float((total.get("UnblendedCost") or {}).get("Amount") or 0.0)
            items.append(
                CostLineItem(
                    line_id=_line_id(source, period, period_start, ["TOTAL"]),
                    period=AggregationPeriod.DAILY if period == AggregationPeriod.WEEKLY else period,
                    period_start=period_start,
                    period_end=period_end,
                    category=CostCategory.UNKNOWN,
                    basis=CostBasis.UNATTRIBUTED,
                    evidence_source=source,
                    amount_usd=amount,
                )
            )
    return items


def _map_keys_to_dimensions(keys: list[str], definitions: list[dict[str, Any]]) -> dict[str, str]:
    mapped: dict[str, str] = {}
    for index, definition in enumerate(definitions):
        if index >= len(keys):
            break
        key_name = definition.get("Key") or definition.get("Type")
        if key_name:
            mapped[str(key_name)] = keys[index]
    return mapped


def _line_id(source: CostEvidenceSource, period: AggregationPeriod, start: date, keys: list[str]) -> str:
    digest = hashlib.sha1(f"{source}:{period}:{start}:{('|'.join(keys))}".encode()).hexdigest()[:16]
    return f"ce:{digest}"


def _weekly_from_daily(items: list[CostLineItem]) -> list[CostLineItem]:
    daily = [item for item in items if item.period == AggregationPeriod.DAILY and item.basis == CostBasis.ACTUAL]
    buckets: dict[tuple, list[CostLineItem]] = {}
    for item in daily:
        week_start = item.period_start - timedelta(days=item.period_start.weekday())
        key = (
            week_start,
            item.account_id,
            item.region,
            item.model,
            item.usage_type,
            item.operation,
            item.category,
            item.evidence_source,
        )
        buckets.setdefault(key, []).append(item)
    weekly: list[CostLineItem] = []
    for key, group in buckets.items():
        week_start = key[0]
        amount = sum(row.amount_usd for row in group)
        weekly.append(
            CostLineItem(
                line_id=_line_id(CostEvidenceSource.COST_EXPLORER, AggregationPeriod.WEEKLY, week_start, [str(key)]),
                period=AggregationPeriod.WEEKLY,
                period_start=week_start,
                period_end=week_start + timedelta(days=7),
                account_id=key[1],
                region=key[2],
                model=key[3],
                usage_type=key[4],
                operation=key[5],
                category=key[6],
                basis=CostBasis.ACTUAL,
                evidence_source=CostEvidenceSource.COST_EXPLORER,
                amount_usd=amount,
                attributes={"rollup": "weekly_from_daily"},
            )
        )
    return weekly
