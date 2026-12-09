"""Read-only PostgreSQL query executor for validated analytics SQL."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg

from backend.sql.validator import validate_sql
from data.ingestion.db import resolve_analyst_dsn


@dataclass(frozen=True)
class QueryResult:
    sql: str
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool


def serialize_value(value: Any) -> Any:
    """Convert database scalars (dates, decimals, UUIDs) into JSON-safe primitives."""
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, UUID):
        return str(value)
    return value


def execute_readonly_sql(
    sql_text: str,
    params: dict[str, Any] | tuple[Any, ...] | list[Any] | None = None,
    dsn: str | None = None,
    max_rows: int = 100,
    timeout_ms: int = 5000,
) -> QueryResult:
    """Validate SQL with SQLGlot and execute inside a read-only analyst_readonly transaction."""
    validated_sql = validate_sql(sql_text, max_limit=max_rows)
    resolved_dsn = resolve_analyst_dsn(dsn)

    with psycopg.connect(resolved_dsn) as conn:
        try:
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY;")
                cur.execute("SET LOCAL ROLE analyst_readonly;")
                cur.execute("SET LOCAL search_path = analytics;")
                cur.execute(f"SET LOCAL statement_timeout = '{int(timeout_ms)}ms';")
                cur.execute(validated_sql, params)
                columns = [desc.name for desc in (cur.description or [])]
                fetched = cur.fetchmany(max_rows + 1)
        finally:
            conn.rollback()

    truncated = len(fetched) > max_rows
    trimmed = fetched[:max_rows]
    rows = [
        {col: serialize_value(val) for col, val in zip(columns, raw_row)}
        for raw_row in trimmed
    ]
    return QueryResult(
        sql=validated_sql,
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=truncated,
    )
