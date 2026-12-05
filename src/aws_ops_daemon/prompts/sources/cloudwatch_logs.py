"""CloudWatch Logs collector for Bedrock model invocation logs."""

from __future__ import annotations

import json
import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import PromptAnalyticsSettings
from aws_ops_daemon.prompts.api_catalog import assert_prompts_operation_allowed
from aws_ops_daemon.prompts.fingerprint import HmacFingerprinter
from aws_ops_daemon.prompts.models import LogSourceKind, NormalizedInvocationRecord
from aws_ops_daemon.prompts.parsing import parse_invocation_log_event
from aws_ops_daemon.prompts.query_controls import PromptQueryBudget

LOGGER = logging.getLogger("aws_ops_daemon.prompts.cloudwatch_logs")


class CloudWatchInvocationLogSource:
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
        log_groups: list[str],
        budget: PromptQueryBudget,
    ) -> list[NormalizedInvocationRecord]:
        if not self._settings.cloudwatch_logs_enabled or not log_groups:
            return []
        assert_prompts_operation_allowed("logs", "FilterLogEvents")
        session = self._session_factory.create_target_session(target)
        client = session.client("logs", region_name=target.region)
        records: list[NormalizedInvocationRecord] = []

        for group in log_groups:
            budget.sources_configured += 1
            group_records = 0
            token: str | None = None
            try:
                while True:
                    if budget.events_truncated:
                        break
                    kwargs: dict[str, Any] = {
                        "logGroupName": group,
                        "startTime": int(budget.window_start.timestamp() * 1000),
                        "endTime": int(budget.window_end.timestamp() * 1000),
                        "limit": min(
                            self._settings.filter_log_events_page_size,
                            self._settings.max_log_events_per_run - budget.events_accepted,
                        ),
                    }
                    if token:
                        kwargs["nextToken"] = token
                    if kwargs["limit"] <= 0:
                        budget.events_truncated = True
                        break
                    budget.filter_log_calls += 1
                    response = client.filter_log_events(**kwargs)
                    events = response.get("events") or []
                    if not events and token is None:
                        budget.sources_missing_logs += 1
                        budget.notes.append(f"cloudwatch_empty:{group}")
                    for event in events:
                        if not budget.accept_event():
                            budget.notes.append("log event budget exhausted")
                            break
                        message = event.get("message")
                        payload = _parse_message(message)
                        if payload is None:
                            continue
                        records.append(
                            parse_invocation_log_event(
                                payload,
                                settings=self._settings,
                                fingerprinter=self._fingerprinter,
                                source_kind=LogSourceKind.CLOUDWATCH_LOGS,
                                source_location=f"cw:{group}",
                            )
                        )
                        group_records += 1
                    token = response.get("nextToken")
                    if not token or budget.events_truncated:
                        break
            except Exception as exc:
                LOGGER.warning("FilterLogEvents failed for %s: %s", group, exc)
                budget.notes.append(f"cloudwatch_failed:{group}:{type(exc).__name__}")
            if group_records == 0 and f"cloudwatch_empty:{group}" not in budget.notes:
                budget.notes.append(f"cloudwatch_no_parseable_events:{group}")
        return records


def _parse_message(message: Any) -> dict[str, Any] | None:
    if message is None:
        return None
    if isinstance(message, dict):
        return message
    if not isinstance(message, str):
        return None
    try:
        payload = json.loads(message)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None
