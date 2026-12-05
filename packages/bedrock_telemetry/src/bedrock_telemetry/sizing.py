"""Estimate prompt-component sizes without retaining raw content."""

from __future__ import annotations

import json
from typing import Any


def estimate_chars(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, str):
        return len(value)
    if isinstance(value, (bytes, bytearray)):
        return len(value)
    if isinstance(value, (int, float, bool)):
        return len(str(value))
    try:
        return len(json.dumps(value, default=str))
    except Exception:  # noqa: BLE001
        return len(str(value))


def estimate_prompt_components(payload: dict[str, Any] | None) -> dict[str, int]:
    """Return size estimates for common Bedrock request body shapes."""
    body = payload or {}
    system = body.get("system")
    messages = body.get("messages")
    prompt = body.get("prompt") or body.get("inputText")
    tools = body.get("toolConfig") or body.get("tools")

    system_chars = estimate_chars(system)
    history_chars = 0
    history_messages = 0
    user_chars = 0
    if isinstance(messages, list):
        history_messages = len(messages)
        history_chars = estimate_chars(messages)
        if messages:
            last = messages[-1]
            if isinstance(last, dict) and str(last.get("role", "")).lower() == "user":
                user_chars = estimate_chars(last.get("content"))
    elif prompt is not None:
        user_chars = estimate_chars(prompt)
        history_chars = user_chars
        history_messages = 1 if user_chars else 0

    return {
        "system_prompt_chars": system_chars,
        "history_message_count": history_messages,
        "history_chars": history_chars,
        "user_prompt_chars": user_chars,
        "tool_definition_chars": estimate_chars(tools),
        "request_body_chars": estimate_chars(body),
    }
