"""Classify Bedrock usage mode and token billing facets from CE/CUR fields.

Heuristics follow AWS Cost Explorer / CUR usage-type naming for Amazon Bedrock
(on-demand, batch, provisioned throughput, cache read/write, embeddings, etc.).
Classification never invents prices — it only labels existing billed rows.
"""

from __future__ import annotations

from aws_ops_daemon.finops.models import CostCategory, TokenKind, UsageMode


def classify_usage_mode(*, usage_type: str | None, operation: str | None) -> UsageMode:
    blob = f"{usage_type or ''} {operation or ''}".lower()
    if "batch" in blob:
        return UsageMode.BATCH
    if any(tok in blob for tok in ("provisioned", "modelunits", "ptu", "provisionedthroughput")):
        return UsageMode.PROVISIONED
    if any(tok in blob for tok in ("ondemand", "on-demand", "on_demand")):
        return UsageMode.ON_DEMAND
    # Default Bedrock inference without explicit mode markers is on-demand.
    if any(tok in blob for tok in ("inference", "invoke", "converse", "token", "embed", "rerank")):
        return UsageMode.ON_DEMAND
    return UsageMode.UNKNOWN


def classify_token_kind(*, usage_type: str | None, operation: str | None) -> TokenKind:
    blob = f"{usage_type or ''} {operation or ''}".lower()
    if "cache" in blob and any(tok in blob for tok in ("read", "hit")):
        return TokenKind.CACHE_READ
    if "cache" in blob and any(tok in blob for tok in ("write", "creation", "create", "miss")):
        return TokenKind.CACHE_WRITE
    if "output" in blob or "completion" in blob:
        return TokenKind.OUTPUT
    if "input" in blob or "prompt" in blob:
        return TokenKind.INPUT
    if any(tok in blob for tok in ("token", "tokens")):
        return TokenKind.OTHER
    return TokenKind.UNKNOWN


def model_from_usage_type(usage_type: str | None) -> str | None:
    """Best-effort model id extraction from Bedrock CE/CUR usage types."""
    if not usage_type:
        return None
    # Common pattern: <region>-<Family>-<Model...>
    parts = usage_type.split("-")
    if len(parts) >= 3:
        candidate = "-".join(parts[2:])
        # Strip trailing token-facet suffixes when present.
        for suffix in (
            "InputTokens",
            "OutputTokens",
            "CacheReadInputTokens",
            "CacheWriteInputTokens",
            "Tokens",
        ):
            if candidate.endswith(suffix) and len(candidate) > len(suffix):
                candidate = candidate[: -len(suffix)].rstrip("-_")
                break
        return candidate or usage_type
    return usage_type


def enrich_line_classification(
    *,
    usage_type: str | None,
    operation: str | None,
    category: CostCategory,
    model: str | None,
) -> tuple[UsageMode, TokenKind, str | None]:
    mode = classify_usage_mode(usage_type=usage_type, operation=operation)
    if category == CostCategory.PROVISIONED_THROUGHPUT:
        mode = UsageMode.PROVISIONED
    token_kind = classify_token_kind(usage_type=usage_type, operation=operation)
    resolved_model = model or model_from_usage_type(usage_type)
    return mode, token_kind, resolved_model
