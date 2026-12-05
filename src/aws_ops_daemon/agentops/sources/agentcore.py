"""Collect AgentCore observability insights (read-only)."""

from __future__ import annotations

import logging
from typing import Any

from aws_ops_daemon.agentops.api_catalog import assert_agentops_operation_allowed
from aws_ops_daemon.agentops.query_controls import AgentOpsQueryBudget
from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AgentOpsSettings

LOGGER = logging.getLogger("aws_ops_daemon.agentops.agentcore")


class AgentCoreInsightsSource:
    """Pull AgentCore insight summaries without invoking agent runtimes."""

    def __init__(self, settings: AgentOpsSettings, session_factory: AwsSessionFactory) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def collect(self, *, target: SessionTarget, budget: AgentOpsQueryBudget) -> list[dict[str, Any]]:
        if not self._settings.agentcore_insights_enabled:
            budget.notes.append("agentcore_insights_disabled")
            return []
        session = self._session_factory.create_target_session(target)
        insights: list[dict[str, Any]] = []

        applications = self._discover_applications(session, budget)
        if not applications:
            budget.notes.append("no_agentcore_insight_applications_discovered")
            return []

        assert_agentops_operation_allowed("bedrock-agentcore", "ListAgentInsights")
        assert_agentops_operation_allowed("bedrock-agentcore", "GetAgentInsight")
        client = session.client("bedrock-agentcore", region_name=target.region)

        for application in applications:
            if not budget.can_fetch_insight():
                budget.notes.append("insight budget exhausted")
                break
            try:
                response = client.list_agent_insights(applicationName=application, maxResults=25)
            except Exception as exc:
                LOGGER.warning("ListAgentInsights failed for %s: %s", application, exc)
                budget.notes.append(f"list_insights_failed:{application}:{type(exc).__name__}")
                continue
            for summary in response.get("agentInsights") or []:
                if not budget.can_fetch_insight():
                    break
                insight_id = summary.get("agentInsightId")
                if not insight_id:
                    continue
                detail = dict(summary)
                try:
                    detail = client.get_agent_insight(
                        applicationName=application,
                        agentInsightId=insight_id,
                    )
                except Exception as exc:
                    budget.notes.append(f"get_insight_failed:{insight_id}:{type(exc).__name__}")
                budget.record_insight()
                insights.append(
                    {
                        "application_name": application,
                        "agent_insight_id": insight_id,
                        "name": detail.get("name") or summary.get("name"),
                        "type": detail.get("type") or summary.get("type"),
                        "description": detail.get("description"),
                        "affected_session_count": detail.get("affectedSessionCount"),
                        "sample_sessions": detail.get("sampleSessions") or [],
                        "root_causes": detail.get("rootCauses") or [],
                        "account_id": target.account.account_id,
                        "region": target.region,
                    }
                )
        return insights

    def _discover_applications(self, session: Any, budget: AgentOpsQueryBudget) -> list[str]:
        assert_agentops_operation_allowed("bedrock-agentcore-control", "ListAgentInsightStores")
        try:
            control = session.client("bedrock-agentcore-control")
            response = control.list_agent_insight_stores()
        except Exception as exc:
            budget.notes.append(f"list_insight_stores_failed:{type(exc).__name__}")
            return []
        names: list[str] = []
        for item in response.get("agentInsightStoreSummaries") or response.get("agentInsightStores") or []:
            name = item.get("applicationName") or item.get("name") or item.get("agentInsightStoreId")
            if name:
                names.append(str(name))
        return sorted(set(names))
