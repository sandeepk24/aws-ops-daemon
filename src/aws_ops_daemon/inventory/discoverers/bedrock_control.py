"""Discover Bedrock models, inference profiles, provisioned throughput, and logging."""

from __future__ import annotations

from typing import Any

from aws_ops_daemon.aws.session import SessionTarget
from aws_ops_daemon.inventory.clients import ReadOnlyClientProxy
from aws_ops_daemon.inventory.discoverers.common import (
    collect_pages,
    resource_id,
    safe_list_tags,
)
from aws_ops_daemon.inventory.models import InventoryResource, ResourceKind


def discover_bedrock_control_plane(
    client: ReadOnlyClientProxy,
    target: SessionTarget,
) -> list[InventoryResource]:
    resources: list[InventoryResource] = []
    resources.extend(_foundation_models(client, target))
    resources.extend(_custom_models(client, target))
    resources.extend(_inference_profiles(client, target))
    resources.extend(_provisioned_throughput(client, target))
    resources.extend(_invocation_logging(client, target))
    return resources


def _foundation_models(client: ReadOnlyClientProxy, target: SessionTarget) -> list[InventoryResource]:
    response = client.list_foundation_models()
    resources: list[InventoryResource] = []
    for summary in response.get("modelSummaries", []) or []:
        model_id = summary.get("modelId") or summary.get("modelArn")
        if not model_id:
            continue
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.FOUNDATION_MODEL.value,
                    target.account.account_id,
                    target.region,
                    str(model_id),
                ),
                kind=ResourceKind.FOUNDATION_MODEL,
                arn=summary.get("modelArn"),
                name=summary.get("modelName") or summary.get("modelId"),
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="bedrock",
                status=(summary.get("modelLifecycle") or {}).get("status"),
                capabilities={
                    "input_modalities": summary.get("inputModalities") or [],
                    "output_modalities": summary.get("outputModalities") or [],
                    "response_streaming_supported": summary.get("responseStreamingSupported"),
                    "customizations_supported": summary.get("customizationsSupported") or [],
                    "inference_types_supported": summary.get("inferenceTypesSupported") or [],
                    "provider_name": summary.get("providerName"),
                },
                attributes={"model_id": summary.get("modelId")},
            )
        )
    return resources


def _custom_models(client: ReadOnlyClientProxy, target: SessionTarget) -> list[InventoryResource]:
    resources: list[InventoryResource] = []
    for summary in collect_pages(client, "ListCustomModels", "modelSummaries"):
        model_arn = summary.get("modelArn")
        model_name = summary.get("modelName")
        identifier = model_arn or model_name
        if not identifier:
            continue
        tags = safe_list_tags(client, model_arn)
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.CUSTOM_MODEL.value,
                    target.account.account_id,
                    target.region,
                    str(identifier),
                ),
                kind=ResourceKind.CUSTOM_MODEL,
                arn=model_arn,
                name=model_name,
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="bedrock",
                status=summary.get("modelStatus") or summary.get("status"),
                tags=tags,
                attributes={
                    "base_model_arn": summary.get("baseModelArn"),
                    "foundation_model_arn": summary.get("foundationModelArn"),
                    "customization_type": summary.get("customizationType"),
                    "owner_account_id": summary.get("ownerAccountId"),
                },
            )
        )
    return resources


def _inference_profiles(client: ReadOnlyClientProxy, target: SessionTarget) -> list[InventoryResource]:
    resources: list[InventoryResource] = []
    for summary in collect_pages(client, "ListInferenceProfiles", "inferenceProfileSummaries"):
        profile_id = summary.get("inferenceProfileId") or summary.get("inferenceProfileArn")
        if not profile_id:
            continue
        details: dict[str, Any] = dict(summary)
        profile_arn = summary.get("inferenceProfileArn")
        try:
            details = client.get_inference_profile(inferenceProfileIdentifier=str(profile_id))
            profile_arn = details.get("inferenceProfileArn") or profile_arn
        except Exception:
            details = dict(summary)
        tags = safe_list_tags(client, profile_arn)
        models = details.get("models") or summary.get("models") or []
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.INFERENCE_PROFILE.value,
                    target.account.account_id,
                    target.region,
                    str(profile_id),
                ),
                kind=ResourceKind.INFERENCE_PROFILE,
                arn=profile_arn,
                name=details.get("inferenceProfileName") or summary.get("inferenceProfileName"),
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="bedrock",
                status=details.get("status") or summary.get("status"),
                tags=tags,
                capabilities={
                    "profile_type": details.get("type") or summary.get("type"),
                    "model_arns": [model.get("modelArn") for model in models if model.get("modelArn")],
                },
                attributes={
                    "inference_profile_id": profile_id,
                    "description": details.get("description") or summary.get("description"),
                    "models": models,
                },
            )
        )
    return resources


def _provisioned_throughput(
    client: ReadOnlyClientProxy,
    target: SessionTarget,
) -> list[InventoryResource]:
    resources: list[InventoryResource] = []
    for summary in collect_pages(
        client,
        "ListProvisionedModelThroughputs",
        "provisionedModelSummaries",
    ):
        arn = summary.get("provisionedModelArn")
        name = summary.get("provisionedModelName")
        identifier = arn or name
        if not identifier:
            continue
        tags = safe_list_tags(client, arn)
        resources.append(
            InventoryResource(
                resource_id=resource_id(
                    ResourceKind.PROVISIONED_THROUGHPUT.value,
                    target.account.account_id,
                    target.region,
                    str(identifier),
                ),
                kind=ResourceKind.PROVISIONED_THROUGHPUT,
                arn=arn,
                name=name,
                account_id=target.account.account_id,
                account_name=target.account.name,
                region=target.region,
                service="bedrock",
                status=summary.get("status"),
                tags=tags,
                attributes={
                    "model_arn": summary.get("modelArn"),
                    "desired_model_arn": summary.get("desiredModelArn"),
                    "foundation_model_arn": summary.get("foundationModelArn"),
                    "model_units": summary.get("modelUnits"),
                    "desired_model_units": summary.get("desiredModelUnits"),
                    "commitment_duration": summary.get("commitmentDuration"),
                },
            )
        )
    return resources


def _invocation_logging(
    client: ReadOnlyClientProxy,
    target: SessionTarget,
) -> list[InventoryResource]:
    response = client.get_model_invocation_logging_configuration()
    logging_config = response.get("loggingConfig") or {}
    s3_config = logging_config.get("s3Config") or {}
    cw_config = logging_config.get("cloudWatchConfig") or {}
    return [
        InventoryResource(
            resource_id=resource_id(
                ResourceKind.MODEL_INVOCATION_LOGGING.value,
                target.account.account_id,
                target.region,
                "account-config",
            ),
            kind=ResourceKind.MODEL_INVOCATION_LOGGING,
            arn=None,
            name="model-invocation-logging",
            account_id=target.account.account_id,
            account_name=target.account.name,
            region=target.region,
            service="bedrock",
            status="configured" if logging_config else "absent",
            attributes={
                "text_data_delivery_enabled": logging_config.get("textDataDeliveryEnabled"),
                "image_data_delivery_enabled": logging_config.get("imageDataDeliveryEnabled"),
                "embedding_data_delivery_enabled": logging_config.get("embeddingDataDeliveryEnabled"),
                "video_data_delivery_enabled": logging_config.get("videoDataDeliveryEnabled"),
                "audio_data_delivery_enabled": logging_config.get("audioDataDeliveryEnabled"),
                "s3_bucket_name": s3_config.get("bucketName"),
                "s3_key_prefix": s3_config.get("keyPrefix"),
                "cloudwatch_log_group": cw_config.get("logGroupName"),
            },
        )
    ]
