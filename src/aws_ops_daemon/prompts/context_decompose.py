"""Decompose measured input tokens across context components without inventing meters.

Component token counts are *estimated* by allocating AWS-reported ``input_tokens``
proportionally to in-memory character proxies collected during secure parsing.
Raw prompt bodies are never required for persistence of these estimates.
"""

from __future__ import annotations

from aws_ops_daemon.prompts.models import ContextComponentTokens, TokenCountBasis


def decompose_input_context_tokens(
    *,
    measured_input_tokens: int | None,
    measured_output_tokens: int | None = None,
    measured_cache_read_tokens: int | None = None,
    measured_cache_write_tokens: int | None = None,
    system_prompt_chars: int | None = None,
    user_prompt_chars: int | None = None,
    history_chars: int | None = None,
    rag_context_chars: int | None = None,
    tool_definition_count: int | None = None,
    tool_result_chars: int | None = None,
    tool_definition_chars_proxy: int | None = None,
) -> ContextComponentTokens:
    """Allocate measured input tokens across structural components.

    Tool definitions without char length use a conservative proxy of
    ``tool_definition_count * 200`` characters when count is known.
    """
    notes: list[str] = []
    if measured_input_tokens is None:
        return ContextComponentTokens(
            measured_output_tokens=measured_output_tokens,
            measured_cache_read_tokens=measured_cache_read_tokens,
            measured_cache_write_tokens=measured_cache_write_tokens,
            basis=TokenCountBasis.MISSING,
            notes=["measured_input_tokens_missing"],
        )

    tool_def_chars = tool_definition_chars_proxy
    if tool_def_chars is None and tool_definition_count:
        tool_def_chars = int(tool_definition_count) * 200
        notes.append("tool_definition_chars_proxied_as_count_x_200")

    shares = {
        "system": max(int(system_prompt_chars or 0), 0),
        "user": max(int(user_prompt_chars or 0), 0),
        "history": max(int(history_chars or 0), 0),
        "rag": max(int(rag_context_chars or 0), 0),
        "tool_definitions": max(int(tool_def_chars or 0), 0),
        "tool_results": max(int(tool_result_chars or 0), 0),
    }
    total_chars = sum(shares.values())
    if total_chars <= 0:
        notes.append("no_component_char_proxies;_other_receives_all_measured_input")
        return ContextComponentTokens(
            measured_input_tokens=measured_input_tokens,
            measured_output_tokens=measured_output_tokens,
            measured_cache_read_tokens=measured_cache_read_tokens,
            measured_cache_write_tokens=measured_cache_write_tokens,
            estimated_other_tokens=measured_input_tokens,
            basis=TokenCountBasis.MIXED,
            allocation_method="all_to_other_when_no_char_shares",
            notes=notes,
        )

    allocated = {
        key: int(round(measured_input_tokens * (chars / total_chars)))
        for key, chars in shares.items()
    }
    # Fix rounding drift on the largest component.
    drift = measured_input_tokens - sum(allocated.values())
    if drift != 0:
        largest = max(allocated, key=allocated.get)
        allocated[largest] += drift

    notes.append("component_tokens_estimated_by_char_share_of_measured_input")
    return ContextComponentTokens(
        measured_input_tokens=measured_input_tokens,
        measured_output_tokens=measured_output_tokens,
        measured_cache_read_tokens=measured_cache_read_tokens,
        measured_cache_write_tokens=measured_cache_write_tokens,
        estimated_system_tokens=allocated["system"] or None,
        estimated_user_tokens=allocated["user"] or None,
        estimated_history_tokens=allocated["history"] or None,
        estimated_rag_tokens=allocated["rag"] or None,
        estimated_tool_definition_tokens=allocated["tool_definitions"] or None,
        estimated_tool_result_tokens=allocated["tool_results"] or None,
        estimated_other_tokens=None,
        basis=TokenCountBasis.MIXED,
        allocation_method="char_share_of_measured_input_tokens",
        notes=notes,
    )
