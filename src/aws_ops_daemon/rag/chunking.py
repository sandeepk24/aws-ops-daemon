"""Extract chunking / parsing / metadata-filter configuration from KB APIs."""

from __future__ import annotations

from typing import Any

from aws_ops_daemon.rag.models import ChunkingStrategy


def parse_chunking_strategy(vector_ingestion: dict[str, Any] | None) -> tuple[
    ChunkingStrategy,
    int | None,
    int | None,
    list[dict[str, Any]],
    str | None,
]:
    """Return strategy, max tokens, overlap %, hierarchical levels, parsing strategy."""
    config = vector_ingestion or {}
    parsing = config.get("parsingConfiguration") or {}
    parsing_strategy = None
    if parsing:
        parsing_strategy = str(
            parsing.get("parsingStrategy")
            or parsing.get("bedrockFoundationModelConfiguration", {}).get("modelArn")
            or "configured"
        )

    chunking = config.get("chunkingConfiguration") or {}
    strategy_raw = str(chunking.get("chunkingStrategy") or "UNKNOWN").upper()
    try:
        strategy = ChunkingStrategy(strategy_raw)
    except ValueError:
        strategy = ChunkingStrategy.UNKNOWN

    max_tokens = None
    overlap = None
    levels: list[dict[str, Any]] = []

    fixed = chunking.get("fixedSizeChunkingConfiguration") or {}
    if fixed:
        max_tokens = _as_int(fixed.get("maxTokens"))
        overlap = _as_int(fixed.get("overlapPercentage"))

    hierarchical = chunking.get("hierarchicalChunkingConfiguration") or {}
    if hierarchical:
        levels = list(hierarchical.get("levelConfigurations") or [])
        if levels and isinstance(levels[0], dict):
            max_tokens = max_tokens or _as_int(levels[0].get("maxTokens"))
        overlap = overlap or _as_int(hierarchical.get("overlapTokens"))

    semantic = chunking.get("semanticChunkingConfiguration") or {}
    if semantic:
        max_tokens = max_tokens or _as_int(semantic.get("maxTokens"))
        overlap = overlap or _as_int(semantic.get("bufferSize"))

    return strategy, max_tokens, overlap, levels, parsing_strategy


def metadata_filtering_supported(kb_details: dict[str, Any], ds_details: dict[str, Any]) -> bool | None:
    """Infer whether metadata filtering capabilities are configured."""
    ds_meta = (ds_details.get("vectorIngestionConfiguration") or {}).get("customTransformationConfiguration")
    meta_cfg = ds_details.get("vectorIngestionConfiguration", {}).get("contextEnrichmentConfiguration")
    explicit = (
        (ds_details.get("dataSourceConfiguration") or {})
        .get("s3Configuration", {})
        .get("bucketOwnerAccountId")
    )
    # Bedrock metadata filters are available when documents carry metadata attributes.
    # Presence of enrichment/transformation or inclusion prefixes is a weak signal.
    if ds_meta or meta_cfg:
        return True
    inclusion = (
        (ds_details.get("dataSourceConfiguration") or {})
        .get("s3Configuration", {})
        .get("inclusionPrefixes")
    )
    if inclusion:
        return True
    storage = kb_details.get("storageConfiguration") or {}
    if storage.get("type"):
        # Unknown until queries observed; keep None for honest coverage.
        return None
    _ = explicit
    return None


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
