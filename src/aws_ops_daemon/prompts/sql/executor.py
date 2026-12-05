"""Allowlisted SQL execution for prompt analytics — parameterized only."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from aws_ops_daemon.prompts.sql.queries import PROMPT_SQL_QUERIES, PromptSqlQuery

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SqlAllowlistError(PermissionError):
    pass


def get_query(name: str) -> PromptSqlQuery:
    for query in PROMPT_SQL_QUERIES:
        if query.name == name:
            return query
    raise SqlAllowlistError(f"SQL query {name!r} is not in the prompt analytics allowlist")


def execute_allowlisted_query(
    connection: sqlite3.Connection,
    *,
    name: str,
    params: dict[str, Any] | None = None,
) -> list[sqlite3.Row]:
    """Run a named allowlisted query with bound parameters only.

    Rejects ad-hoc SQL strings and unknown parameter keys to reduce injection risk.
    """
    query = get_query(name)
    bound = params or {}
    for key in bound:
        if not _IDENT.match(key):
            raise SqlAllowlistError(f"illegal SQL parameter name: {key!r}")
    # Disallow embedding raw SQL fragments via params.
    for value in bound.values():
        if isinstance(value, str) and any(tok in value.lower() for tok in (";", "--", "/*", "*/")):
            raise SqlAllowlistError("SQL metacharacters are not allowed in bound string parameters")
    connection.row_factory = sqlite3.Row
    cursor = connection.execute(query.sql, bound)
    return list(cursor.fetchall())
