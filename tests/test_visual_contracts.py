"""Unit tests for closed visual response contracts and dataset validation."""

import unittest

from pydantic import ValidationError

from backend.api.schemas import ChartSpec, DatasetColumn, DatasetSpec
from backend.api.visuals import (
    ChartValidationError,
    build_visual_payload,
    validate_charts_against_datasets,
)


class TestVisualContracts(unittest.TestCase):
    def test_rejects_unknown_chart_type_via_pydantic(self) -> None:
        with self.assertRaises(ValidationError):
            ChartSpec(
                id="c1",
                type="pie_chart",  # type: ignore[arg-type]
                title="Invalid",
                data_source="query_result_001",
            )

    def test_rejects_missing_dataset_or_invalid_column_key(self) -> None:
        ds = DatasetSpec(
            id="query_result_001",
            title="Top Scorers",
            columns=[
                DatasetColumn(key="player_name", label="Player", type="string"),
                DatasetColumn(key="goals", label="Goals", type="integer"),
            ],
            rows=[{"player_name": "Kylian Mbappé", "goals": 8}],
        )

        with self.assertRaises(ChartValidationError):
            validate_charts_against_datasets(
                [
                    ChartSpec(
                        id="c1",
                        type="bar_chart",
                        title="Missing source",
                        data_source="wrong_id",
                        x_key="player_name",
                        y_key="goals",
                    )
                ],
                [ds],
            )

        with self.assertRaises(ChartValidationError):
            validate_charts_against_datasets(
                [
                    ChartSpec(
                        id="c2",
                        type="bar_chart",
                        title="Bad column",
                        data_source="query_result_001",
                        x_key="player_name",
                        y_key="xg",
                    )
                ],
                [ds],
            )

    def test_build_visual_payload_infers_bar_and_timeline_and_radar(self) -> None:
        datasets, charts = build_visual_payload(
            ["player_name", "goals", "xg"],
            [
                {"player_name": "Kylian Mbappé", "goals": 8, "xg": 5.2},
                {"player_name": "Lionel Messi", "goals": 7, "xg": 6.6},
            ],
            title="Top Scorers",
        )
        self.assertEqual(len(datasets), 1)
        self.assertEqual(charts[0].type, "bar_chart")
        self.assertEqual(charts[0].x_key, "player_name")
        self.assertEqual(charts[0].y_key, "goals")

        _, timeline_charts = build_visual_payload(
            ["match_date", "xg"],
            [
                {"match_date": "2022-11-22", "xg": 2.1},
                {"match_date": "2022-11-26", "xg": 1.4},
            ],
            title="Match xG",
        )
        self.assertEqual(timeline_charts[0].type, "timeline")
        self.assertEqual(timeline_charts[0].x_key, "match_date")

        _, radar_charts = build_visual_payload(
            ["player_name", "xg_per90", "xa_per90", "progressive_passes_per90"],
            [
                {
                    "player_name": "Lionel Messi",
                    "xg_per90": 0.85,
                    "xa_per90": 0.42,
                    "progressive_passes_per90": 7.1,
                },
                {
                    "player_name": "Kylian Mbappé",
                    "xg_per90": 0.78,
                    "xa_per90": 0.31,
                    "progressive_passes_per90": 3.2,
                },
            ],
            title="Comparison",
        )
        self.assertEqual(radar_charts[0].type, "radar_chart")
        self.assertEqual(radar_charts[0].category_key, "player_name")
