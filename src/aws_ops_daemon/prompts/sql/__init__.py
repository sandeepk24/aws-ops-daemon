"""Reusable SQL query library for invocation-log analytics tables."""

from aws_ops_daemon.prompts.sql.executor import (
    SqlAllowlistError,
    execute_allowlisted_query,
    get_query,
)
from aws_ops_daemon.prompts.sql.queries import PROMPT_SQL_QUERIES, PromptSqlQuery, get_prompt_sql

__all__ = [
    "PROMPT_SQL_QUERIES",
    "PromptSqlQuery",
    "SqlAllowlistError",
    "execute_allowlisted_query",
    "get_prompt_sql",
    "get_query",
]
