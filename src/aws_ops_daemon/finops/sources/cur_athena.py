"""Configurable CUR / CUR 2.0 Athena cost source."""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import date
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import CurAthenaSettings, FinOpsSettings
from aws_ops_daemon.finops.api_catalog import assert_finops_operation_allowed
from aws_ops_daemon.finops.attribution import categorize_usage
from aws_ops_daemon.finops.models import (
    AggregationPeriod,
    CostBasis,
    CostEvidenceSource,
    CostLineItem,
)
from aws_ops_daemon.finops.usage_classify import enrich_line_classification

LOGGER = logging.getLogger("aws_ops_daemon.finops.cur")


class AthenaQueryBudgetExceeded(RuntimeError):
    """Raised when StartQueryExecution would exceed the configured Athena query budget."""


class CurAthenaSource:
    """Query a configured CUR or CUR 2.0 Athena table for Bedrock-related costs."""

    def __init__(
        self,
        settings: FinOpsSettings,
        session_factory: AwsSessionFactory,
        target: SessionTarget,
    ) -> None:
        self._settings = settings
        self._cur = settings.cur_athena
        self._session_factory = session_factory
        self._target = target
        self._queries_started = 0

    def collect(self, *, start: date, end: date) -> list[CostLineItem]:
        if not self._cur.enabled:
            return []
        assert_finops_operation_allowed("athena", "StartQueryExecution")
        assert_finops_operation_allowed("athena", "GetQueryExecution")
        assert_finops_operation_allowed("athena", "GetQueryResults")
        if self._queries_started >= self._cur.max_queries_per_run:
            raise AthenaQueryBudgetExceeded(
                f"Athena query budget exhausted ({self._cur.max_queries_per_run} max StartQueryExecution)"
            )

        session = self._session_factory.create_target_session(self._target)
        client = session.client("athena", region_name=self._target.region)
        sql = self._build_sql(start, end)
        self._queries_started += 1
        execution_id = client.start_query_execution(
            QueryString=sql,
            QueryExecutionContext={
                "Database": self._cur.database,
                "Catalog": self._cur.catalog,
            },
            ResultConfiguration={"OutputLocation": self._cur.output_s3_uri},
            WorkGroup=self._cur.workgroup,
        )["QueryExecutionId"]
        self._wait(client, execution_id)
        rows = self._fetch_all_results(client, execution_id)
        source = (
            CostEvidenceSource.CUR_V2
            if self._cur.cur_version == "CUR_2_0"
            else CostEvidenceSource.CUR
        )
        return [_row_to_line_item(row, source) for row in rows]

    def _build_sql(self, start: date, end: date) -> str:
        # Column names differ between CUR 1.0 and CUR 2.0; keep both mappings explicit.
        if self._cur.cur_version == "CUR_2_0":
            return f"""
SELECT
  DATE(line_item_usage_start_date) AS usage_date,
  line_item_usage_account_id AS account_id,
  product_region AS region,
  line_item_usage_type AS usage_type,
  line_item_operation AS operation,
  product_inference_profile_arn AS inference_profile,
  resource_tags['user_Application'] AS application,
  SUM(line_item_unblended_cost) AS amount_usd,
  SUM(line_item_usage_amount) AS usage_quantity,
  arbitrary(pricing_unit) AS usage_unit
FROM {self._cur.database}.{self._cur.table}
WHERE line_item_usage_start_date >= DATE '{start.isoformat()}'
  AND line_item_usage_start_date < DATE '{end.isoformat()}'
  AND (
    product_product_name LIKE '%Bedrock%'
    OR line_item_product_code LIKE '%Bedrock%'
    OR product_product_name LIKE '%AgentCore%'
  )
GROUP BY 1,2,3,4,5,6,7
ORDER BY 1
""".strip()
        return f"""
SELECT
  DATE(line_item_usage_start_date) AS usage_date,
  line_item_usage_account_id AS account_id,
  product_region AS region,
  line_item_usage_type AS usage_type,
  line_item_operation AS operation,
  NULL AS inference_profile,
  resource_tags_user_application AS application,
  SUM(line_item_unblended_cost) AS amount_usd,
  SUM(line_item_usage_amount) AS usage_quantity,
  arbitrary(pricing_unit) AS usage_unit
FROM {self._cur.database}.{self._cur.table}
WHERE line_item_usage_start_date >= DATE '{start.isoformat()}'
  AND line_item_usage_start_date < DATE '{end.isoformat()}'
  AND (
    product_product_name LIKE '%Bedrock%'
    OR line_item_product_code LIKE '%Bedrock%'
  )
GROUP BY 1,2,3,4,5,6,7
ORDER BY 1
""".strip()

    def _wait(self, client: Any, execution_id: str) -> None:
        deadline = time.time() + self._cur.query_timeout_seconds
        while time.time() < deadline:
            status = client.get_query_execution(QueryExecutionId=execution_id)
            state = status["QueryExecution"]["Status"]["State"]
            if state == "SUCCEEDED":
                return
            if state in {"FAILED", "CANCELLED"}:
                reason = status["QueryExecution"]["Status"].get("StateChangeReason", state)
                raise RuntimeError(f"Athena CUR query {execution_id} {state}: {reason}")
            time.sleep(2)
        raise TimeoutError(f"Athena CUR query {execution_id} timed out")

    def _fetch_all_results(self, client: Any, execution_id: str) -> list[dict[str, Any]]:
        token: str | None = None
        headers: list[str] | None = None
        rows: list[dict[str, Any]] = []
        while True:
            kwargs: dict[str, Any] = {"QueryExecutionId": execution_id}
            if token:
                kwargs["NextToken"] = token
            response = client.get_query_results(**kwargs)
            result_rows = response.get("ResultSet", {}).get("Rows") or []
            if headers is None and result_rows:
                headers = [col.get("VarCharValue", "") for col in result_rows[0].get("Data", [])]
                result_rows = result_rows[1:]
            for row in result_rows:
                values = [col.get("VarCharValue") for col in row.get("Data", [])]
                if headers is None:
                    continue
                rows.append(dict(zip(headers, values, strict=False)))
            token = response.get("NextToken")
            if not token:
                break
        return rows


def _row_to_line_item(row: dict[str, Any], source: CostEvidenceSource) -> CostLineItem:
    usage_date = date.fromisoformat(str(row["usage_date"]))
    usage_type = row.get("usage_type")
    operation = row.get("operation")
    amount = float(row.get("amount_usd") or 0.0)
    application = row.get("application")
    category = categorize_usage(usage_type=usage_type, operation=operation)
    usage_mode, token_kind, model = enrich_line_classification(
        usage_type=usage_type,
        operation=operation,
        category=category,
        model=row.get("model") or None,
    )
    digest = hashlib.sha1(
        f"{source}:{usage_date}:{row.get('account_id')}:{usage_type}:{operation}:{application}:{model}".encode()
    ).hexdigest()[:16]
    return CostLineItem(
        line_id=f"cur:{digest}",
        period=AggregationPeriod.DAILY,
        period_start=usage_date,
        period_end=usage_date,
        account_id=row.get("account_id"),
        region=row.get("region"),
        model=model,
        usage_type=usage_type,
        operation=operation,
        inference_profile=row.get("inference_profile"),
        application=application,
        cost_allocation_tags={"Application": application} if application else {},
        category=category,
        usage_mode=usage_mode,
        token_kind=token_kind,
        basis=CostBasis.ALLOCATED if application else CostBasis.ACTUAL,
        evidence_source=source,
        amount_usd=amount,
        usage_quantity=float(row["usage_quantity"]) if row.get("usage_quantity") not in (None, "") else None,
        usage_unit=row.get("usage_unit"),
    )
