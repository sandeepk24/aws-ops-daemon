"""Model-specific schema adapters for invocation-log body JSON."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aws_ops_daemon.prompts.parsing.common import (
    as_dict,
    as_list,
    count_tool_definitions,
    estimate_rag_context_chars,
    estimate_tool_definition_chars,
    estimate_tool_result_chars,
    extract_system_text,
    first_int,
    flatten_messages_text,
    model_family,
    text_from_content_blocks,
)
from aws_ops_daemon.prompts.untrusted import UntrustedText


@dataclass
class ExtractedPromptStructure:
    adapter_name: str
    system_text: UntrustedText = field(default_factory=lambda: UntrustedText(""))
    history_text: UntrustedText = field(default_factory=lambda: UntrustedText(""))
    history_message_count: int = 0
    user_prompt_text: UntrustedText = field(default_factory=lambda: UntrustedText(""))
    output_text: UntrustedText = field(default_factory=lambda: UntrustedText(""))
    tool_definition_count: int = 0
    tool_definition_chars: int = 0
    tool_result_chars: int = 0
    rag_context_chars: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    warnings: list[str] = field(default_factory=list)


def adapt_invocation_bodies(
    *,
    model_id: str | None,
    operation: str,
    input_body: Any,
    output_body: Any,
    input_token_count: Any = None,
    output_token_count: Any = None,
) -> ExtractedPromptStructure:
    family = model_family(model_id)
    input_dict = as_dict(input_body)
    output_dict = as_dict(output_body)

    if operation.lower().startswith("converse"):
        extracted = _adapt_converse(input_dict, output_dict, adapter_name=f"converse:{family}")
    elif family == "anthropic":
        extracted = _adapt_anthropic_invoke(input_dict, output_dict)
    elif family == "amazon_titan":
        extracted = _adapt_titan_invoke(input_dict, output_dict)
    elif family == "meta_llama":
        extracted = _adapt_llama_invoke(input_dict, output_dict)
    elif family == "mistral":
        extracted = _adapt_mistral_invoke(input_dict, output_dict)
    else:
        extracted = _adapt_generic_invoke(input_dict, output_dict, adapter_name=f"invoke:{family}")

    extracted.input_tokens = first_int(
        extracted.input_tokens,
        input_token_count,
        _usage_get(output_dict, "inputTokens", "input_tokens", "prompt_tokens"),
        _usage_get(input_dict, "inputTokens"),
    )
    extracted.output_tokens = first_int(
        extracted.output_tokens,
        output_token_count,
        _usage_get(output_dict, "outputTokens", "output_tokens", "completion_tokens"),
    )
    extracted.cache_read_tokens = first_int(
        extracted.cache_read_tokens,
        _usage_get(
            output_dict,
            "cacheReadInputTokens",
            "cacheReadInputTokenCount",
            "cache_read_input_tokens",
        ),
        _usage_get(input_dict, "cacheReadInputTokens", "cacheReadInputTokenCount"),
    )
    extracted.cache_write_tokens = first_int(
        extracted.cache_write_tokens,
        _usage_get(
            output_dict,
            "cacheWriteInputTokens",
            "cacheWriteInputTokenCount",
            "cache_creation_input_tokens",
        ),
        _usage_get(input_dict, "cacheWriteInputTokens", "cacheWriteInputTokenCount"),
    )
    return extracted


def _adapt_converse(
    input_dict: dict[str, Any],
    output_dict: dict[str, Any],
    *,
    adapter_name: str,
) -> ExtractedPromptStructure:
    system = extract_system_text(input_dict.get("system"))
    messages = as_list(input_dict.get("messages"))
    history_text, history_count, _ = flatten_messages_text(messages)
    user_prompt = UntrustedText("")
    if messages:
        last = messages[-1]
        if isinstance(last, dict) and str(last.get("role", "")).lower() == "user":
            content = last.get("content")
            user_prompt = (
                UntrustedText(content)
                if isinstance(content, str)
                else text_from_content_blocks(content)
            )
    output_message = as_dict(output_dict.get("output")).get("message") or output_dict.get("message")
    output_text = UntrustedText("")
    if isinstance(output_message, dict):
        content = output_message.get("content")
        output_text = (
            UntrustedText(content) if isinstance(content, str) else text_from_content_blocks(content)
        )
    elif isinstance(output_dict.get("text"), str):
        output_text = UntrustedText(str(output_dict["text"]))

    usage = as_dict(output_dict.get("usage"))
    return ExtractedPromptStructure(
        adapter_name=adapter_name,
        system_text=system,
        history_text=history_text,
        history_message_count=history_count,
        user_prompt_text=user_prompt,
        output_text=output_text,
        tool_definition_count=count_tool_definitions(input_dict),
        tool_definition_chars=estimate_tool_definition_chars(input_dict),
        tool_result_chars=estimate_tool_result_chars(messages),
        rag_context_chars=estimate_rag_context_chars(messages, system),
        input_tokens=first_int(usage.get("inputTokens"), usage.get("inputTokenCount")),
        output_tokens=first_int(usage.get("outputTokens"), usage.get("outputTokenCount")),
        cache_read_tokens=first_int(usage.get("cacheReadInputTokens")),
        cache_write_tokens=first_int(usage.get("cacheWriteInputTokens")),
    )


def _adapt_anthropic_invoke(
    input_dict: dict[str, Any],
    output_dict: dict[str, Any],
) -> ExtractedPromptStructure:
    system = extract_system_text(input_dict.get("system"))
    messages = as_list(input_dict.get("messages"))
    if messages:
        history_text, history_count, _ = flatten_messages_text(messages)
        last = messages[-1] if messages else {}
        user_prompt = text_from_content_blocks(as_dict(last).get("content"))
    else:
        # Legacy prompt field
        prompt = UntrustedText(str(input_dict.get("prompt") or ""))
        history_text, history_count, user_prompt = prompt, 1 if not prompt.is_empty() else 0, prompt
    output_text = text_from_content_blocks(output_dict.get("content"))
    if output_text.is_empty() and isinstance(output_dict.get("completion"), str):
        output_text = UntrustedText(str(output_dict["completion"]))
    usage = as_dict(output_dict.get("usage"))
    return ExtractedPromptStructure(
        adapter_name="invoke:anthropic",
        system_text=system,
        history_text=history_text,
        history_message_count=history_count,
        user_prompt_text=user_prompt,
        output_text=output_text,
        tool_definition_count=count_tool_definitions(input_dict),
        tool_definition_chars=estimate_tool_definition_chars(input_dict),
        tool_result_chars=estimate_tool_result_chars(messages),
        rag_context_chars=estimate_rag_context_chars(messages, system),
        input_tokens=first_int(usage.get("input_tokens")),
        output_tokens=first_int(usage.get("output_tokens")),
        cache_read_tokens=first_int(usage.get("cache_read_input_tokens")),
        cache_write_tokens=first_int(usage.get("cache_creation_input_tokens")),
    )


def _adapt_titan_invoke(
    input_dict: dict[str, Any],
    output_dict: dict[str, Any],
) -> ExtractedPromptStructure:
    prompt = UntrustedText(str(input_dict.get("inputText") or input_dict.get("prompt") or ""))
    results = as_list(output_dict.get("results"))
    output_chunks = []
    for result in results:
        if isinstance(result, dict) and isinstance(result.get("outputText"), str):
            output_chunks.append(result["outputText"])
    output_text = UntrustedText("\n".join(output_chunks) if output_chunks else str(output_dict.get("outputText") or ""))
    return ExtractedPromptStructure(
        adapter_name="invoke:amazon_titan",
        user_prompt_text=prompt,
        history_text=prompt,
        history_message_count=1 if not prompt.is_empty() else 0,
        output_text=output_text,
        input_tokens=first_int(input_dict.get("inputTextTokenCount"), output_dict.get("inputTextTokenCount")),
        output_tokens=first_int(
            as_dict(results[0] if results else {}).get("tokenCount"),
            output_dict.get("outputTextTokenCount"),
        ),
    )


def _adapt_llama_invoke(
    input_dict: dict[str, Any],
    output_dict: dict[str, Any],
) -> ExtractedPromptStructure:
    prompt = UntrustedText(str(input_dict.get("prompt") or ""))
    output_text = UntrustedText(str(output_dict.get("generation") or output_dict.get("outputs") or ""))
    return ExtractedPromptStructure(
        adapter_name="invoke:meta_llama",
        user_prompt_text=prompt,
        history_text=prompt,
        history_message_count=1 if not prompt.is_empty() else 0,
        output_text=output_text,
        input_tokens=first_int(output_dict.get("prompt_token_count")),
        output_tokens=first_int(output_dict.get("generation_token_count")),
    )


def _adapt_mistral_invoke(
    input_dict: dict[str, Any],
    output_dict: dict[str, Any],
) -> ExtractedPromptStructure:
    prompt = UntrustedText(str(input_dict.get("prompt") or ""))
    outputs = as_list(output_dict.get("outputs"))
    chunks = [str(as_dict(item).get("text") or "") for item in outputs]
    output_text = UntrustedText("\n".join(chunks))
    return ExtractedPromptStructure(
        adapter_name="invoke:mistral",
        user_prompt_text=prompt,
        history_text=prompt,
        history_message_count=1 if not prompt.is_empty() else 0,
        output_text=output_text,
    )


def _adapt_generic_invoke(
    input_dict: dict[str, Any],
    output_dict: dict[str, Any],
    *,
    adapter_name: str,
) -> ExtractedPromptStructure:
    prompt = UntrustedText(
        str(
            input_dict.get("prompt")
            or input_dict.get("inputText")
            or input_dict.get("text")
            or ""
        )
    )
    if prompt.is_empty() and input_dict.get("messages"):
        return _adapt_converse(input_dict, output_dict, adapter_name=adapter_name)
    output_text = UntrustedText(
        str(
            output_dict.get("completion")
            or output_dict.get("generation")
            or output_dict.get("outputText")
            or output_dict.get("text")
            or ""
        )
    )
    return ExtractedPromptStructure(
        adapter_name=adapter_name,
        user_prompt_text=prompt,
        history_text=prompt,
        history_message_count=1 if not prompt.is_empty() else 0,
        output_text=output_text,
        tool_definition_count=count_tool_definitions(input_dict),
        tool_definition_chars=estimate_tool_definition_chars(input_dict),
        warnings=["generic_invoke_adapter"],
    )


def _usage_get(payload: dict[str, Any], *keys: str) -> Any:
    usage = as_dict(payload.get("usage"))
    for key in keys:
        if key in usage:
            return usage.get(key)
        if key in payload:
            return payload.get(key)
    return None
