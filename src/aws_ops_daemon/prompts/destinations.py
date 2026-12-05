"""Resolve approved CloudWatch Logs and S3 invocation-log destinations."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import PromptAnalyticsSettings, PromptS3Destination
from aws_ops_daemon.prompts.api_catalog import assert_prompts_operation_allowed

LOGGER = logging.getLogger("aws_ops_daemon.prompts.destinations")


@dataclass(frozen=True)
class ResolvedDestinations:
    log_groups: list[str]
    s3_destinations: list[PromptS3Destination]
    notes: list[str]


def resolve_destinations(
    settings: PromptAnalyticsSettings,
    session_factory: AwsSessionFactory,
    target: SessionTarget,
) -> ResolvedDestinations:
    log_groups = list(settings.cloudwatch_log_group_names)
    s3_destinations = list(settings.approved_s3_destinations)
    notes: list[str] = []

    if settings.discover_from_inventory_logging_config:
        try:
            assert_prompts_operation_allowed("bedrock", "GetModelInvocationLoggingConfiguration")
            session = session_factory.create_target_session(target)
            client = session.client("bedrock", region_name=target.region)
            response = client.get_model_invocation_logging_configuration()
            logging_config = response.get("loggingConfig") or {}
            cw = logging_config.get("cloudWatchConfig") or {}
            s3 = logging_config.get("s3Config") or {}
            group = cw.get("logGroupName")
            if group and group not in log_groups:
                log_groups.append(str(group))
                notes.append(f"discovered_log_group:{group}")
            bucket = s3.get("bucketName")
            if bucket:
                candidate = PromptS3Destination(
                    bucket=str(bucket),
                    key_prefix=str(s3.get("keyPrefix") or ""),
                    region=target.region,
                )
                # Only use discovered S3 if it matches an approved destination
                # (exact bucket, prefix under approved prefix) or approvals are empty
                # and discover-only mode is being used carefully.
                if _is_approved(candidate, settings.approved_s3_destinations):
                    if candidate not in s3_destinations:
                        s3_destinations.append(candidate)
                        notes.append(f"discovered_approved_s3:{candidate.bucket}/{candidate.key_prefix}")
                elif settings.approved_s3_destinations:
                    notes.append(
                        f"discovered_s3_not_in_allowlist:{bucket}; refused until approved in config"
                    )
                else:
                    notes.append(
                        f"discovered_s3_without_allowlist:{bucket}; refused "
                        "(configure prompts.approved_s3_destinations explicitly)"
                    )
        except Exception as exc:
            LOGGER.warning("invocation logging config discovery failed: %s", exc)
            notes.append(f"logging_config_discovery_failed:{type(exc).__name__}")

    return ResolvedDestinations(log_groups=log_groups, s3_destinations=s3_destinations, notes=notes)


def _is_approved(candidate: PromptS3Destination, approved: list[PromptS3Destination]) -> bool:
    for dest in approved:
        if dest.bucket != candidate.bucket:
            continue
        # Candidate prefix must be equal to or nested under approved prefix.
        approved_prefix = dest.key_prefix.lstrip("/")
        candidate_prefix = candidate.key_prefix.lstrip("/")
        if candidate_prefix.startswith(approved_prefix):
            return True
    return False


def assert_s3_destination_approved(
    bucket: str,
    key: str,
    approved: list[PromptS3Destination],
) -> PromptS3Destination:
    for dest in approved:
        if dest.bucket != bucket:
            continue
        prefix = dest.key_prefix.lstrip("/")
        if key.lstrip("/").startswith(prefix):
            return dest
    raise PermissionError(f"s3://{bucket}/{key} is not an approved invocation-log destination")
