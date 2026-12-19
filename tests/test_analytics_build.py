"""Unit and PostgreSQL parity tests for Gold analytics schema and metric catalog."""

import unittest

import psycopg
import pytest

from data.ingestion.build_analytics import (
    build_analytics,
    classify_role_bucket,
    compute_per90,
    is_progressive_pass,
    load_metric_catalog,
)
from data.ingestion.db import resolve_dsn


def _has_populated_analytics_db() -> bool:
    try:
        dsn = resolve_dsn()
        with psycopg.connect(dsn) as conn:
            row = conn.execute("SELECT count(*) FROM analytics.team_stats;").fetchone()
            return row is not None and row[0] == 32
    except Exception:
        return False


class TestAnalyticsHelpers(unittest.TestCase):
    def test_load_metric_catalog(self) -> None:
        catalog = load_metric_catalog()
        self.assertEqual(catalog["version"], "v1.0.0")
        self.assertEqual(set(catalog["role_buckets"].keys()), {"GK", "DF", "MF", "FW"})

    def test_classify_role_bucket(self) -> None:
        buckets = load_metric_catalog()["role_buckets"]
        self.assertEqual(classify_role_bucket("Goalkeeper", buckets), "GK")
        self.assertEqual(classify_role_bucket("Right Center Back", buckets), "DF")
        self.assertEqual(classify_role_bucket("Center Attacking Midfield", buckets), "MF")
        self.assertEqual(classify_role_bucket("Left Wing", buckets), "FW")
        self.assertIsNone(classify_role_bucket(None, buckets))

    def test_is_progressive_pass(self) -> None:
        # Advances >= 10 yards in opponent half
        self.assertTrue(is_progressive_pass(65.0, 40.0, 80.0, 40.0, None, None))
        # Moves >= 25% closer to (120, 40) from own half
        self.assertTrue(is_progressive_pass(40.0, 40.0, 65.0, 40.0, None, None))
        # Lateral/short pass
        self.assertFalse(is_progressive_pass(50.0, 40.0, 52.0, 55.0, None, None))
        # Set-piece restart excluded
        self.assertFalse(is_progressive_pass(65.0, 40.0, 85.0, 40.0, None, "Free Kick"))
        # Incomplete pass excluded
        self.assertFalse(is_progressive_pass(65.0, 40.0, 85.0, 40.0, "Incomplete", None))

    def test_compute_per90(self) -> None:
        self.assertAlmostEqual(compute_per90(3, 270.0), 1.0)
        self.assertIsNone(compute_per90(3, 0.0))


@pytest.mark.integration
@unittest.skipUnless(_has_populated_analytics_db(), "Populated analytics tables not available")
class TestAnalyticsPostgresParity(unittest.TestCase):
    def test_team_match_and_team_stats_parity(self) -> None:
        with psycopg.connect(resolve_dsn()) as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*),
                    SUM(goals_for),
                    SUM(shot_goals),
                    SUM(own_goals_for),
                    SUM(shots),
                    SUM(passes_completed),
                    SUM(pass_attempts)
                FROM analytics.team_match_stats;
                """
            ).fetchone()
            self.assertEqual(row, (128, 172, 169, 3, 1453, 56346, 68079))

            ts_row = conn.execute(
                """
                SELECT COUNT(*), SUM(goals_for), SUM(wins + draws + losses)
                FROM analytics.team_stats;
                """
            ).fetchone()
            self.assertEqual(ts_row, (32, 172, 128))

    def test_player_stats_and_views_parity(self) -> None:
        with psycopg.connect(resolve_dsn()) as conn:
            ps_row = conn.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE minutes_played < 0),
                    COUNT(*) FILTER (WHERE xg_per90 = 'NaN'::double precision),
                    SUM(goals),
                    SUM(passes_completed)
                FROM analytics.player_stats;
                """
            ).fetchone()
            self.assertEqual(ps_row, (0, 0, 169, 56346))

            self.assertEqual(conn.execute("SELECT COUNT(*) FROM analytics.v_shots;").fetchone()[0], 1494)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM analytics.v_shots WHERE period < 5;").fetchone()[0],
                1453,
            )
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM analytics.v_passes;").fetchone()[0], 68515)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM analytics.v_passes WHERE is_completed;").fetchone()[0],
                56346,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM analytics.v_match_timeline;").fetchone()[0],
                234637,
            )

    def test_build_analytics_is_idempotent(self) -> None:
        summary = build_analytics(resolve_dsn(), apply_schema=False)
        self.assertEqual(summary.team_match_stats_rows, 128)
        self.assertEqual(summary.team_stats_rows, 32)
        self.assertEqual(summary.player_match_stats_rows, 1998)
        self.assertEqual(summary.player_stats_rows, 681)


if __name__ == "__main__":
    unittest.main()
