"""Comparison contracts and checks against the published match facts."""

import sqlite3
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
import pytest

from backend.api.comparisons import METRICS, _dataset, _facts_sql, run_comparison
from backend.api.dashboards import _fetch_dashboard_detail, add_widget
from backend.api.schemas import AddDashboardWidgetRequest, ComparisonRequest
from data.ingestion.db import resolve_dsn


class TestComparisons(unittest.TestCase):
    def test_scoped_sql_uses_weighted_rates_and_eligible_ranks(self) -> None:
        sql = _facts_sql("player")
        self.assertIn("90.0 * xg / NULLIF(minutes_played, 0)", sql)
        self.assertIn("SUM(minutes_played)", sql)
        self.assertIn("PERCENT_RANK() OVER (ORDER BY xg_per90)", sql)
        self.assertIn("stage_name <> 'Group Stage'", sql)
        self.assertIn("minutes_played >= %(minutes)s", sql)
        self.assertIn("role_bucket = %(role)s", sql)

    def test_knockout_weighting_and_cohort_with_fixture_facts(self) -> None:
        # SQLite exercises the window math; fixture roles are constant per player.
        sql = _facts_sql("player").replace(
            "mode() WITHIN GROUP (ORDER BY role_bucket)", "MAX(role_bucket)"
        ).replace("%(role)s::text", "CAST(:role AS TEXT)")
        for key in ("stage", "minutes", "role", "team"):
            sql = sql.replace(f"%({key})s", f":{key}")
        with sqlite3.connect(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("ATTACH DATABASE ':memory:' AS analytics")
            metrics = ", ".join(f"{key} REAL" for key, _, _ in METRICS)
            conn.execute(f"""CREATE TABLE analytics.player_match_stats (
                competition_id INTEGER, season_id INTEGER, player_id INTEGER, player_name TEXT,
                team_name TEXT, role_bucket TEXT, stage_name TEXT, minutes_played REAL, {metrics})""")
            for player, role, stage, minutes, xg in (
                (1, "Midfielder", "Final", 90, 1.0),
                (1, "Midfielder", "Quarter-finals", 30, 1.0),
                (1, "Midfielder", "Group Stage", 90, 9.0),
                (2, "Midfielder", "Final", 180, 1.5),
                (3, "Forward", "Final", 180, 8.0),
                (4, "Midfielder", "Final", 45, 1.0),
            ):
                values = (43, 106, player, str(player), "Team", role, stage, minutes, xg, *([0] * 6))
                conn.execute("INSERT INTO analytics.player_match_stats VALUES (" +
                             ",".join("?" for _ in values) + ")", values)
            rows = conn.execute(sql, {"stage": "knockout", "minutes": 120,
                                      "role": "Midfielder", "team": False}).fetchall()
        by_id = {row["entity_id"]: row for row in rows}
        self.assertAlmostEqual(by_id[1]["xg_per90"], 1.5)
        self.assertAlmostEqual(by_id[2]["xg_per90"], 0.75)
        self.assertEqual(by_id[1]["xg_rank"], 1.0)
        self.assertEqual(by_id[2]["xg_rank"], 0.0)
        self.assertEqual(sum(row["eligible"] for row in rows), 2)

    def test_deltas_cohort_and_visual_bindings(self) -> None:
        def subject(id: int, name: str, value: float, eligible: bool) -> dict:
            row = {"entity_id": id, "entity_name": name, "team_name": name, "role_bucket": None,
                   "matches_played": 2, "minutes_played": 180, "eligible": eligible}
            for key, _, _ in METRICS:
                row[key + "_per90"] = value
                row[key + "_rank"] = 0.0 if eligible else None
                row[key] = value * 2
            return row

        rows = [subject(1, "A", 0.75, True), subject(2, "B", 0.25, False),
                subject(3, "C", 1.0, True)]
        conn = MagicMock()
        conn.__enter__.return_value = conn
        conn.execute.return_value.fetchall.side_effect = [
            rows, [{"player_id": 1, "player_nickname": "Player A"}],
            rows, [{"player_id": 1, "player_nickname": "Player A"}],
        ]
        with patch("backend.api.comparisons.psycopg.connect", return_value=conn), \
             patch("backend.api.comparisons._shots") as shots:
            shots.side_effect = lambda _conn, _req, id: _dataset(
                f"shots_{id}", "Shots", [],
                ["location_x", "location_y", "statsbomb_xg", "outcome_name", "player_name"])
            request = ComparisonRequest(mode="player", entity_a_id=1, entity_b_id=2,
                                        stage_scope="knockout", role_bucket="FW", min_minutes=180)
            result = run_comparison(request, dsn="unused")
            reverse = run_comparison(request.model_copy(update={"entity_a_id": 2, "entity_b_id": 1}), dsn="unused")
        self.assertEqual(result.cohort_size, 2)
        self.assertEqual(result.cohort_label, "Forwards · ≥ 180 mins · knockout")
        self.assertEqual(result.benchmark.means["xg"], 0.875)
        self.assertEqual(result.deltas[0].delta, 0.5)
        self.assertEqual(reverse.deltas[0].delta, -0.5)
        self.assertEqual(result.entity_a.nickname, "Player A")
        self.assertIsNone(result.entity_b.nickname)
        self.assertEqual(result.charts[2].secondary_data_source, result.shots_b.id)
        self.assertEqual(result.charts[0].benchmark_values, [50] * len(METRICS))
        self.assertEqual(conn.execute.call_args_list[0].args[1]["stage"], "knockout")

    @pytest.mark.integration
    def test_knockout_rates_match_independent_database_totals(self) -> None:
        try:
            conn = psycopg.connect(resolve_dsn(), connect_timeout=2)
        except (ValueError, psycopg.Error) as exc:
            self.skipTest(f"Published PostgreSQL data unavailable: {type(exc).__name__}")
        with conn:
            rows = conn.execute(
                """SELECT player_id, 90.0 * SUM(xg) / SUM(minutes_played)
                   FROM analytics.player_match_stats
                   WHERE competition_id = 43 AND season_id = 106 AND stage_name <> 'Group Stage'
                   GROUP BY player_id HAVING SUM(minutes_played) >= 180
                   ORDER BY player_id LIMIT 2"""
            ).fetchall()
        if len(rows) < 2:
            self.skipTest("Published knockout facts unavailable")
        result = run_comparison(ComparisonRequest(mode="player", entity_a_id=rows[0][0],
                                entity_b_id=rows[1][0], stage_scope="knockout"))
        self.assertAlmostEqual(result.deltas[0].value_a, rows[0][1])
        self.assertAlmostEqual(result.deltas[0].value_b, rows[1][1])

    @pytest.mark.integration
    def test_dual_shot_map_dashboard_round_trip(self) -> None:
        try:
            conn = psycopg.connect(resolve_dsn(), row_factory=dict_row, connect_timeout=2)
        except (ValueError, psycopg.Error) as exc:
            self.skipTest(f"Published PostgreSQL data unavailable: {type(exc).__name__}")
        with conn:
            try:
                players = conn.execute(
                    """SELECT player_id FROM analytics.player_stats
                       WHERE competition_id = 43 AND season_id = 106
                       ORDER BY minutes_played DESC LIMIT 2"""
                ).fetchall()
                if len(players) < 2:
                    self.skipTest("Published player facts unavailable")
                result = run_comparison(ComparisonRequest(
                    mode="player", entity_a_id=players[0]["player_id"], entity_b_id=players[1]["player_id"],
                ))
                dashboard_id = str(uuid4())
                conn.execute("INSERT INTO ai.dashboards (dashboard_id, title, is_current) VALUES (%s, %s, false)",
                             (dashboard_id, f"Comparison round trip {dashboard_id}"))
                request = AddDashboardWidgetRequest(chart=result.charts[2], dataset=result.shots_a,
                                                    secondary_dataset=result.shots_b)
                # Suppress the service's commit so the test can roll back the transaction.
                transaction = MagicMock(wraps=conn)
                transaction.__enter__.return_value = transaction
                transaction.__exit__.return_value = False
                transaction.commit.return_value = None
                with patch("backend.api.dashboards.psycopg.connect", return_value=transaction):
                    add_widget(dashboard_id, request)
                widget = _fetch_dashboard_detail(conn, dashboard_id).widgets[0]
                self.assertEqual(widget.chart, request.chart)
                self.assertEqual(widget.dataset, request.dataset)
                self.assertEqual(widget.secondary_dataset, request.secondary_dataset)
            finally:
                conn.rollback()


if __name__ == "__main__":
    unittest.main()
