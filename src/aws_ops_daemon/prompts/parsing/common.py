"""Shared extraction helpers for untrusted invocation-log payloads."""

from __future__ import annotations

import json
from typing import Any

from aws_ops_daemon.prompts.models import InvocationOperation
from aws_ops_daemon.prompts.untrusted import UntrustedText


def as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def text_from_content_blocks(blocks: Any) -> UntrustedText:
    parts: list[str] = []
    for block in as_list(blocks):
        if isinstance(block, str):
            parts.append(block)
            continue
        if not isinstance(block, dict):
            continue
        if isinstance(block.get("text"), str):
            parts.append(block["text"])
        elif isinstance(block.get("content"), str):
            parts.append(block["content"])
        elif "toolResult" in block or block.get("type") == "tool_result":
            parts.append(json.dumps(block.get("toolResult") or block, default=str)[:200_000])
        elif "document" in block or block.get("type") in {"document", "image", "video", "audio"}:
            parts.append(f"[{block.get('type', 'media')}]")
    return UntrustedText("\n".join(parts))


def flatten_messages_text(messages: Any) -> tuple[UntrustedText, int, int]:
    """Return concatenated message text, message count, and total chars."""
    parts: list[str] = []
    count = 0
    for message in as_list(messages):
        if not isinstance(message, dict):
            continue
        count += 1
        content = message.get("content")
        if isinstance(content, str):
            parts.append(content)
        else:
            parts.append(text_from_content_blocks(content).for_fingerprint())
    joined = UntrustedText("\n".join(parts))
    return joined, count, joined.char_length


def extract_system_text(system_field: Any) -> UntrustedText:
    if isinstance(system_field, str):
        return UntrustedText(system_field)
    if isinstance(system_field, list):
        return text_from_content_blocks(system_field)
    if isinstance(system_field, dict):
        return text_from_content_blocks([system_field])
    return UntrustedText("")


def detect_operation(raw: dict[str, Any]) -> InvocationOperation:
    operation = str(raw.get("operation") or raw.get("api") or raw.get("eventName") or "")
    normalized = operation.replace("_", "").replace(" ", "").lower()
    mapping = {
        "converse": InvocationOperation.CONVERSE,
        "conversestream": InvocationOperation.CONVERSE_STREAM,
        "invokemodel": InvocationOperation.INVOKE_MODEL,
        "invokemodelwithresponsestream": InvocationOperation.INVOKE_MODEL_WITH_RESPONSE_STREAM,
    }
    return mapping.get(normalized, InvocationOperation.UNKNOWN)


def model_family(model_id: str | None) -> str:
    if not model_id:
        return "unknown"
    lowered = model_id.lower()
    if "anthropic" in lowered or "claude" in lowered:
        return "anthropic"
    if "amazon.titan" in lowered or "titan-" in lowered:
        return "amazon_titan"
    if "meta.llama" in lowered or "llama" in lowered:
        return "meta_llama"
    if "mistral" in lowered:
        return "mistral"
    if "cohere" in lowered:
        return "cohere"
    if "ai21" in lowered:
        return "ai21"
    return "generic"


def count_tool_definitions(payload: dict[str, Any]) -> int:
    return len(_tool_definition_list(payload))


def estimate_tool_definition_chars(payload: dict[str, Any]) -> int:
    """Character proxy for tool schemas without retaining the schema body."""
    tools = _tool_definition_list(payload)
    if not tools:
        return 0
    return len(json.dumps(tools, default=str))


def _tool_definition_list(payload: dict[str, Any]) -> list[Any]:
    tool_config = payload.get("toolConfig") or payload.get("tools") or {}
    if isinstance(tool_config, list):
        return tool_config
    if isinstance(tool_config, dict):
        tools = tool_config.get("tools") or tool_config.get("toolSpec") or []
        if isinstance(tools, list):
            return tools
    tools = payload.get("tools")
    if isinstance(tools, list):
        return tools
    return []


def estimate_tool_result_chars(messages: Any) -> int:
    total = 0
    for message in as_list(messages):
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        for block in as_list(content) if not isinstance(content, str) else []:
            if not isinstance(block, dict):
                continue
            if "toolResult" in block or block.get("type") in {"tool_result", "toolResult"}:
                total += len(json.dumps(block, default=str))
    return total


def estimate_rag_context_chars(messages: Any, system_text: UntrustedText) -> int:
    """Heuristic RAG contribution from retrieval-like message/system content."""
    score = 0
    haystacks = [system_text.for_fingerprint()]
    for message in as_list(messages):
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "").lower()
        content = message.get("content")
        text = content if isinstance(content, str) else text_from_content_blocks(content).for_fingerprint()
        if role in {"assistant", "user", "system"} and any(
            marker in text.lower()
            for marker in ("retrieved", "knowledge base", "context:", "source:", "document:")
        ):
            score += len(text)
        haystacks.append(text)
    joined = "\n".join(haystacks).lower()
    if "knowledge base" in joined or "retrieved context" in joined:
        score = max(score, len(joined) // 4)
    return score


def first_int(*values: Any) -> int | None:
    for value in values:
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None
