"""Unit tests for deterministic spatial and match-flow analytics tools."""

import unittest
from unittest.mock import patch

from backend.api.visuals import validate_charts_against_datasets
from backend.sql.executor import QueryResult
from backend.tools.spatial import (
    generate_pass_network,
    generate_pitch_heatmap,
    generate_shot_map,
    generate_xg_race,
)


class TestSpatialTools(unittest.TestCase):
    @patch("backend.tools.spatial.execute_readonly_sql")
    def test_generate_shot_map_returns_validated_dataset_and_spec(self, mock_exec) -> None:
        mock_exec.return_value = QueryResult(
            sql="SELECT ...",
            columns=[
                "event_id",
                "match_id",
                "stage_name",
                "team_id",
                "team_name",
                "player_id",
                "player_name",
                "period",
                "minute",
                "second",
                "location_x",
                "location_y",
                "end_location_x",
                "end_location_y",
                "statsbomb_xg",
                "outcome_name",
                "shot_type_name",
                "body_part_name",
                "technique_name",
                "is_goal",
            ],
            rows=[
                {
                    "event_id": "s1",
                    "match_id": 3869685,
                    "stage_name": "Final",
                    "team_id": 779,
                    "team_name": "Argentina",
                    "player_id": 5503,
                    "player_name": "Lionel Messi",
                    "period": 1,
                    "minute": 22,
                    "second": 10,
                    "location_x": 108.0,
                    "location_y": 40.0,
                    "end_location_x": 120.0,
                    "end_location_y": 38.2,
                    "statsbomb_xg": 0.7835,
                    "outcome_name": "Goal",
                    "shot_type_name": "Penalty",
                    "body_part_name": "Left Foot",
                    "technique_name": "Normal",
                    "is_goal": True,
                }
            ],
            row_count=1,
            truncated=False,
        )
        ds, chart = generate_shot_map(match_id=3869685, team_id=779)
        self.assertEqual(ds.provenance.coordinate_system, "statsbomb_120x80")
        self.assertEqual(chart.type, "shot_map")
        self.assertEqual(chart.pitch_mode, "attacking_half")
        validated = validate_charts_against_datasets([chart], [ds])
        self.assertEqual(len(validated), 1)

    @patch("backend.tools.spatial.execute_readonly_sql")
    def test_generate_pass_network_pairs_nodes_and_edges(self, mock_exec) -> None:
        mock_exec.side_effect = [
            QueryResult(
                sql="SELECT nodes",
                columns=["player_id", "player_name", "avg_x", "avg_y", "passes_count", "progressive_passes"],
                rows=[
                    {"player_id": 1, "player_name": "Messi", "avg_x": 82.0, "avg_y": 45.0, "passes_count": 32, "progressive_passes": 7},
                    {"player_id": 2, "player_name": "De Paul", "avg_x": 64.0, "avg_y": 55.0, "passes_count": 48, "progressive_passes": 9},
                ],
                row_count=2,
                truncated=False,
            ),
            QueryResult(
                sql="SELECT edges",
                columns=["player_id", "player_name", "recipient_id", "recipient_name", "pass_count", "progressive_count"],
                rows=[
                    {"player_id": 2, "player_name": "De Paul", "recipient_id": 1, "recipient_name": "Messi", "pass_count": 11, "progressive_count": 3}
                ],
                row_count=1,
                truncated=False,
            ),
        ]
        datasets, chart = generate_pass_network(match_id=3869685, team_id=779, min_passes=3)
        self.assertEqual(len(datasets), 2)
        self.assertEqual(chart.type, "pass_network")
        self.assertEqual(chart.secondary_data_source, datasets[1].id)
        validated = validate_charts_against_datasets([chart], datasets)
        self.assertEqual(len(validated), 1)

    @patch("backend.tools.spatial.execute_readonly_sql")
    def test_generate_xg_race_computes_cumulative_step_series(self, mock_exec) -> None:
        mock_exec.return_value = QueryResult(
            sql="SELECT shots",
            columns=["team_name", "period", "minute", "second", "player_name", "statsbomb_xg", "outcome_name", "is_goal"],
            rows=[
                {"team_name": "Argentina", "period": 1, "minute": 22, "second": 5, "player_name": "Messi", "statsbomb_xg": 0.78, "outcome_name": "Goal", "is_goal": True},
                {"team_name": "Argentina", "period": 1, "minute": 36, "second": 1, "player_name": "Di María", "statsbomb_xg": 0.42, "outcome_name": "Goal", "is_goal": True},
                {"team_name": "France", "period": 2, "minute": 80, "second": 15, "player_name": "Mbappé", "statsbomb_xg": 0.78, "outcome_name": "Goal", "is_goal": True},
            ],
            row_count=3,
            truncated=False,
        )
        ds, chart = generate_xg_race(match_id=3869685)
        self.assertEqual(chart.type, "xg_timeline")
        arg_final = [r for r in ds.rows if r["team_name"] == "Argentina"][-1]
        self.assertAlmostEqual(arg_final["cum_xg"], 1.2, places=2)
        validated = validate_charts_against_datasets([chart], [ds])
        self.assertEqual(len(validated), 1)

    @patch("backend.tools.spatial.execute_readonly_sql")
    def test_generate_pitch_heatmap_returns_binned_grid(self, mock_exec) -> None:
        mock_exec.return_value = QueryResult(
            sql="SELECT bins",
            columns=["bin_x", "bin_y", "event_count"],
            rows=[{"bin_x": 65.0, "bin_y": 35.0, "event_count": 24}],
            row_count=1,
            truncated=False,
        )
        ds, chart = generate_pitch_heatmap(team_id=779, event_type="Pass")
        self.assertEqual(chart.type, "pitch_heatmap")
        validated = validate_charts_against_datasets([chart], [ds])
        self.assertEqual(len(validated), 1)


if __name__ == "__main__":
    unittest.main()
