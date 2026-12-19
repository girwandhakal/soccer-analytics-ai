"""Unit and PostgreSQL role-isolation tests for the Phase 2 SQL gate."""

import unittest

import psycopg
import pytest

from backend.sql.executor import execute_readonly_sql
from backend.sql.schema_context import build_schema_context
from backend.sql.validator import SQLValidationError, validate_sql
from data.ingestion.db import resolve_analyst_dsn


def _has_analyst_role() -> bool:
    try:
        with psycopg.connect(resolve_analyst_dsn()) as conn:
            row = conn.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = 'analyst_readonly';"
            ).fetchone()
            return row is not None
    except Exception:
        return False


class TestSQLValidator(unittest.TestCase):
    def test_accepts_approved_select_and_cte_and_enforces_limit(self) -> None:
        sql = validate_sql("SELECT team_name, goals_for FROM analytics.team_stats ORDER BY goals_for DESC")
        self.assertIn("LIMIT 100", sql)

        clamped = validate_sql("SELECT player_name FROM player_stats LIMIT 500")
        self.assertIn("LIMIT 100", clamped)

        cte_sql = validate_sql(
            "WITH top_p AS (SELECT player_id, passes_completed FROM analytics.player_stats) "
            "SELECT * FROM top_p LIMIT 10"
        )
        self.assertIn("WITH top_p AS", cte_sql)

    def test_rejects_write_multi_statement_lock_and_unapproved_tables(self) -> None:
        bad_queries = [
            "",
            "SELECT team_name FROM analytics.team_stats; SELECT 1",
            "DELETE FROM analytics.team_stats",
            "INSERT INTO analytics.team_stats (team_id) VALUES (1)",
            "UPDATE analytics.team_stats SET wins = 0",
            "SELECT * FROM analytics.team_stats FOR UPDATE",
            "SELECT * FROM core.events",
            "SELECT * FROM raw.matches",
            "SELECT * FROM ai.conversations",
            "SELECT pg_sleep(5) FROM analytics.team_stats",
            "SELECT * FROM unknown_table",
        ]
        for query in bad_queries:
            with self.subTest(query=query):
                with self.assertRaises(SQLValidationError):
                    validate_sql(query)

    def test_schema_context_contains_approved_relations_and_catalog(self) -> None:
        ctx = build_schema_context()
        for relation in (
            "analytics.player_match_stats",
            "analytics.team_match_stats",
            "analytics.player_stats",
            "analytics.team_stats",
            "analytics.v_shots",
            "analytics.v_passes",
            "analytics.v_match_timeline",
            "v1.0.0",
        ):
            self.assertIn(relation, ctx)


@pytest.mark.integration
@unittest.skipUnless(_has_analyst_role(), "analyst_readonly PostgreSQL role not available")
class TestSQLGatePostgres(unittest.TestCase):
    def test_execute_readonly_sql_reads_analytics(self) -> None:
        res = execute_readonly_sql(
            "SELECT team_name, goals_for FROM analytics.team_stats ORDER BY goals_for DESC LIMIT 5"
        )
        self.assertEqual(res.row_count, 5)
        self.assertFalse(res.truncated)
        self.assertEqual(res.columns, ["team_name", "goals_for"])

    def test_analyst_readonly_role_denied_on_core_raw_and_ai(self) -> None:
        with psycopg.connect(resolve_analyst_dsn()) as conn:
            for schema_table in ("core.events", "raw.matches", "ai.conversations"):
                with self.subTest(target=schema_table):
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                        with conn.cursor() as cur:
                            cur.execute("SET TRANSACTION READ ONLY;")
                            cur.execute("SET LOCAL ROLE analyst_readonly;")
                            cur.execute(f"SELECT count(*) FROM {schema_table};")
                    conn.rollback()


if __name__ == "__main__":
    unittest.main()
