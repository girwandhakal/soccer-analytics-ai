"""SQLGlot AST validation gate for generated read-only analytics queries."""

import sqlglot
from sqlglot import exp


APPROVED_RELATIONS: frozenset[str] = frozenset(
    {
        "player_match_stats",
        "team_match_stats",
        "player_stats",
        "team_stats",
        "v_shots",
        "v_passes",
        "v_match_timeline",
    }
)

FORBIDDEN_NODE_TYPES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Command,
    exp.Lock,
    exp.Copy,
    exp.Merge,
    exp.Into,
)

FORBIDDEN_FUNCTIONS: frozenset[str] = frozenset(
    {
        "pg_sleep",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "lo_import",
        "lo_export",
        "dblink",
        "dblink_exec",
        "set_config",
    }
)


class SQLValidationError(ValueError):
    """Raised when a SQL candidate fails read-only or allowlist validation."""


def validate_sql(sql_text: str, max_limit: int = 100) -> str:
    """Validate and normalize a single PostgreSQL SELECT over approved analytics.* relations."""
    if not sql_text or not sql_text.strip():
        raise SQLValidationError("SQL query is empty.")

    try:
        statements = sqlglot.parse(sql_text, read="postgres")
    except sqlglot.errors.ParseError as exc:
        raise SQLValidationError(f"SQL syntax error: {exc}") from exc

    statements = [stmt for stmt in statements if stmt is not None]
    if len(statements) != 1:
        raise SQLValidationError(
            f"Expected exactly 1 SQL statement, found {len(statements)}."
        )

    stmt = statements[0]
    if not isinstance(stmt, (exp.Select, exp.Union)):
        raise SQLValidationError(
            f"Only read-only SELECT queries are allowed (got {type(stmt).__name__})."
        )

    for node in stmt.walk():
        if isinstance(node, FORBIDDEN_NODE_TYPES):
            raise SQLValidationError(
                f"Forbidden SQL operation: {type(node).__name__}."
            )
        if isinstance(node, exp.Anonymous) and node.name.lower() in FORBIDDEN_FUNCTIONS:
            raise SQLValidationError(f"Forbidden SQL function: {node.name}.")
        if isinstance(node, exp.Func) and node.sql_name().lower() in FORBIDDEN_FUNCTIONS:
            raise SQLValidationError(f"Forbidden SQL function: {node.sql_name()}.")

    cte_names = {
        cte.alias_or_name.lower()
        for cte in stmt.find_all(exp.CTE)
        if cte.alias_or_name
    }

    tables = list(stmt.find_all(exp.Table))
    if not tables:
        raise SQLValidationError("Query must reference at least one approved analytics relation.")

    for table in tables:
        table_name = table.name.lower()
        schema_name = table.db.lower()
        if not schema_name and table_name in cte_names:
            continue
        if schema_name and schema_name != "analytics":
            raise SQLValidationError(
                f"Schema '{table.db}' is not accessible; only 'analytics' is approved."
            )
        if table_name not in APPROVED_RELATIONS:
            raise SQLValidationError(
                f"Relation '{table.name}' is not in the approved analytics allowlist."
            )

    limit_expr = stmt.args.get("limit")
    if limit_expr is None:
        stmt = stmt.limit(max_limit)
    else:
        limit_val = limit_expr.expression
        if not (isinstance(limit_val, exp.Literal) and limit_val.is_int and int(limit_val.this) <= max_limit):
            stmt = stmt.limit(max_limit)

    return stmt.sql(dialect="postgres")
