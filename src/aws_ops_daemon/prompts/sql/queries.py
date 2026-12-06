"""Reusable SQL against the normalized invocation-log analytics schema.

These queries operate on redacted/fingerprint tables only — never on raw
prompt or response bodies.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PromptSqlQuery:
    name: str
    description: str
    sql: str


PROMPT_SQL_QUERIES: tuple[PromptSqlQuery, ...] = (
    PromptSqlQuery(
        name="expensive_prompt_templates",
        description="Rank prompt templates by estimated spend or token proxy.",
        sql="""
SELECT
  prompt_template_fingerprint,
  model_id,
  application,
  COUNT(*) AS invocation_count,
  SUM(COALESCE(input_tokens, 0)) AS total_input_tokens,
  SUM(COALESCE(output_tokens, 0)) AS total_output_tokens,
  SUM(estimated_usd) AS total_estimated_usd,
  AVG(latency_ms) AS avg_latency_ms
FROM prompt_invocation_records
WHERE prompt_template_fingerprint IS NOT NULL
GROUP BY prompt_template_fingerprint, model_id, application
ORDER BY
  CASE WHEN SUM(estimated_usd) IS NULL THEN 1 ELSE 0 END,
  SUM(estimated_usd) DESC,
  SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)) DESC
LIMIT :top_n
""".strip(),
    ),
    PromptSqlQuery(
        name="top_principals_by_spend",
        description="Top pseudonymous principals by estimated spend (no raw ARNs).",
        sql="""
SELECT
  principal_fingerprint,
  principal_kind,
  COUNT(*) AS invocation_count,
  SUM(estimated_usd) AS total_estimated_usd,
  SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)) AS total_tokens
FROM prompt_invocation_records
WHERE principal_fingerprint IS NOT NULL
GROUP BY principal_fingerprint, principal_kind
ORDER BY
  CASE WHEN SUM(estimated_usd) IS NULL THEN 1 ELSE 0 END,
  SUM(estimated_usd) DESC,
  total_tokens DESC
LIMIT :top_n
""".strip(),
    ),
    PromptSqlQuery(
        name="top_applications_by_spend",
        description="Top applications by estimated spend / token proxy.",
        sql="""
SELECT
  COALESCE(application, 'unattributed-application') AS application,
  COUNT(*) AS invocation_count,
  SUM(estimated_usd) AS total_estimated_usd,
  SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)) AS total_tokens
FROM prompt_invocation_records
GROUP BY COALESCE(application, 'unattributed-application')
ORDER BY
  CASE WHEN SUM(estimated_usd) IS NULL THEN 1 ELSE 0 END,
  SUM(estimated_usd) DESC,
  total_tokens DESC
LIMIT :top_n
""".strip(),
    ),
    PromptSqlQuery(
        name="repeated_prompt_prefixes",
        description="Detect repeated static prompt prefixes via keyed HMAC fingerprints.",
        sql="""
SELECT
  prompt_prefix_fingerprint,
  COUNT(*) AS occurrence_count,
  COUNT(DISTINCT request_id) AS distinct_requests,
  MIN(timestamp) AS first_seen,
  MAX(timestamp) AS last_seen
FROM prompt_invocation_records
WHERE prompt_prefix_fingerprint IS NOT NULL
GROUP BY prompt_prefix_fingerprint
HAVING COUNT(*) >= :min_count
ORDER BY occurrence_count DESC
""".strip(),
    ),
    PromptSqlQuery(
        name="duplicate_requests",
        description="Exact duplicate request fingerprints.",
        sql="""
SELECT
  full_request_fingerprint,
  COUNT(*) AS occurrence_count,
  model_id,
  application
FROM prompt_invocation_records
WHERE full_request_fingerprint IS NOT NULL
GROUP BY full_request_fingerprint, model_id, application
HAVING COUNT(*) >= :min_count
ORDER BY occurrence_count DESC
""".strip(),
    ),
    PromptSqlQuery(
        name="system_prompt_and_history_growth",
        description="Observe system prompt size and conversation history growth.",
        sql="""
SELECT
  date(timestamp) AS day,
  MAX(system_prompt_chars) AS max_system_prompt_chars,
  AVG(system_prompt_chars) AS avg_system_prompt_chars,
  MAX(history_message_count) AS max_history_messages,
  AVG(history_message_count) AS avg_history_messages,
  MAX(history_chars) AS max_history_chars
FROM prompt_invocation_records
GROUP BY date(timestamp)
ORDER BY day
""".strip(),
    ),
    PromptSqlQuery(
        name="context_bloat_candidates",
        description="Flag excessive tools, tool results, outputs, and RAG context.",
        sql="""
SELECT
  record_id,
  model_id,
  application,
  tool_definition_count,
  tool_result_chars,
  output_tokens,
  rag_context_chars
FROM prompt_invocation_records
WHERE
  COALESCE(tool_definition_count, 0) >= :tool_threshold
  OR COALESCE(tool_result_chars, 0) >= :tool_result_threshold
  OR COALESCE(output_tokens, 0) >= :output_threshold
  OR COALESCE(rag_context_chars, 0) >= :rag_threshold
ORDER BY
  COALESCE(output_tokens, 0) DESC,
  COALESCE(rag_context_chars, 0) DESC
""".strip(),
    ),
    PromptSqlQuery(
        name="prompt_cost_latency_distribution",
        description="Sample-level cost and latency values for distribution analytics.",
        sql="""
SELECT
  estimated_usd,
  latency_ms,
  COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0) AS total_tokens
FROM prompt_invocation_records
WHERE estimated_usd IS NOT NULL OR latency_ms IS NOT NULL
""".strip(),
    ),
    PromptSqlQuery(
        name="coverage_gaps",
        description="Coverage gaps: missing metadata and unattributed estimated costs.",
        sql="""
SELECT
  COUNT(*) AS records_parsed,
  SUM(CASE WHEN request_id IS NULL THEN 1 ELSE 0 END) AS missing_request_id,
  SUM(CASE WHEN model_id IS NULL THEN 1 ELSE 0 END) AS missing_model_id,
  SUM(CASE WHEN principal_fingerprint IS NULL THEN 1 ELSE 0 END) AS missing_principal,
  SUM(CASE WHEN input_tokens IS NULL OR output_tokens IS NULL THEN 1 ELSE 0 END) AS missing_token_counts,
  SUM(CASE WHEN latency_ms IS NULL THEN 1 ELSE 0 END) AS missing_latency,
  SUM(CASE WHEN application IS NULL THEN 1 ELSE 0 END) AS missing_application_tag,
  SUM(CASE WHEN estimated_usd IS NULL THEN 1 ELSE 0 END) AS unattributed_estimated_cost_records
FROM prompt_invocation_records
""".strip(),
    ),
    PromptSqlQuery(
        name="expensive_sessions",
        description="Rank sessions by model-call amplification and token spend.",
        sql="""
SELECT
  session_id,
  COALESCE(application, 'unattributed-application') AS application,
  COUNT(*) AS model_calls,
  SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)) AS total_tokens,
  SUM(estimated_usd) AS total_estimated_usd
FROM prompt_invocation_records
WHERE session_id IS NOT NULL
GROUP BY session_id, COALESCE(application, 'unattributed-application')
ORDER BY model_calls DESC, total_tokens DESC
LIMIT :top_n
""".strip(),
    ),
    PromptSqlQuery(
        name="expensive_prompt_template_ids",
        description="Rank SDK prompt_template_id values by estimated spend or tokens.",
        sql="""
SELECT
  prompt_template_id,
  model_id,
  application,
  COUNT(*) AS invocation_count,
  SUM(COALESCE(input_tokens, 0)) AS total_input_tokens,
  SUM(COALESCE(output_tokens, 0)) AS total_output_tokens,
  SUM(estimated_usd) AS total_estimated_usd
FROM prompt_invocation_records
WHERE prompt_template_id IS NOT NULL
GROUP BY prompt_template_id, model_id, application
ORDER BY
  CASE WHEN SUM(estimated_usd) IS NULL THEN 1 ELSE 0 END,
  SUM(estimated_usd) DESC,
  SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)) DESC
LIMIT :top_n
""".strip(),
    ),
)


def get_prompt_sql(name: str) -> PromptSqlQuery:
    for query in PROMPT_SQL_QUERIES:
        if query.name == name:
            return query
    raise KeyError(f"unknown prompt SQL query: {name}")
