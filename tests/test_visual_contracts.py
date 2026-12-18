"""Unit tests for closed visual response contracts and dataset validation."""

import unittest

from pydantic import ValidationError

from backend.api.schemas import ChartSpec, DatasetColumn, DatasetProvenance, DatasetSpec
from backend.api.visuals import (
    ChartValidationError,
    SEQUENCE_COORDINATE_SYSTEM,
    build_visual_payload,
    summarize_dataset_for_planner,
    validate_charts_against_datasets,
)


class TestVisualContracts(unittest.TestCase):
    def test_sequence_map_requires_both_datasets_and_tactical_provenance(self) -> None:
        provenance = DatasetProvenance(
            coordinate_system=SEQUENCE_COORDINATE_SYSTEM,
            scope_note="Semantic encoder unavailable (fts_fallback)",
        )
        chart = ChartSpec(
            id="sequence_map", title="Possessions", type="sequence_map",
            data_source="sequence_summary", secondary_data_source="sequence_events",
        )
        summary = DatasetSpec(
            id="sequence_summary", title="Possessions", rows=[], provenance=provenance,
            columns=[DatasetColumn(key=key, label=key, type="string")
                     for key in ("possession_uid", "match_label", "team_name")],
        )
        events = DatasetSpec(
            id="sequence_events", title="Steps", rows=[], provenance=provenance,
            columns=[DatasetColumn(key=key, label=key, type=kind) for key, kind in (
                ("possession_uid", "string"), ("step_index", "integer"), ("x", "number"),
                ("y", "number"), ("type_name", "string"),
            )],
        )
        self.assertEqual(validate_charts_against_datasets([chart], [summary, events]), [chart])
        for invalid in (
            [summary],
            [summary.model_copy(update={"columns": summary.columns[:-1]}), events],
            [summary, events.model_copy(update={"columns": events.columns[:-1]})],
            [summary, events.model_copy(update={"provenance": DatasetProvenance()})],
            [summary, events.model_copy(update={"provenance": provenance.model_copy(update={"scope_note": "Other"})})],
        ):
            with self.subTest(datasets=invalid), self.assertRaises(ChartValidationError):
                validate_charts_against_datasets([chart], invalid)

    def test_dual_shot_map_requires_both_datasets_and_labels(self) -> None:
        columns = [DatasetColumn(key=k, label=k, type="number") for k in ("x", "y")]
        first = DatasetSpec(id="a", title="A", columns=columns, rows=[])
        second = DatasetSpec(id="b", title="B", columns=columns, rows=[])
        chart = ChartSpec(id="dual", type="dual_shot_map", title="Shots", data_source="a",
                          secondary_data_source="b", x_key="x", y_key="y",
                          comparison_labels=["A", "B"])
        self.assertEqual(validate_charts_against_datasets([chart], [first, second]), [chart])
        with self.assertRaises(ChartValidationError):
            validate_charts_against_datasets([chart], [first])

    def test_rejects_unknown_chart_type_via_pydantic(self) -> None:
        with self.assertRaises(ValidationError):
            ChartSpec(
                id="c1",
                type="unknown_chart",  # type: ignore[arg-type]
                title="Invalid",
                data_source="query_result_001",
            )

    def test_prefers_pie_for_valid_part_to_whole_values(self) -> None:
        rows = [{"half": "First half", "goals": 8}, {"half": "Second half", "goals": 12}]
        _, charts = build_visual_payload(["half", "goals"], rows, prefer_pie=True)
        self.assertEqual(
            (charts[0].type, charts[0].category_key, charts[0].y_key),
            ("pie_chart", "half", "goals"),
        )
        for invalid in (
            [rows[0], {**rows[1], "goals": -1}],
            [{**row, "goals": 0} for row in rows],
            [rows[0], rows[0]],
        ):
            _, charts = build_visual_payload(["half", "goals"], invalid, prefer_pie=True)
            self.assertTrue(all(chart.type != "pie_chart" for chart in charts))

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

    def test_validates_advanced_chart_types_and_summarizes_dataset(self) -> None:
        ds = DatasetSpec(
            id="players_001",
            title="Attacking Rates",
            columns=[
                DatasetColumn(key="player_name", label="Player", type="string"),
                DatasetColumn(key="npxg_per90", label="npxG / 90", type="number"),
                DatasetColumn(key="xa_per90", label="xA / 90", type="number"),
                DatasetColumn(key="xg_per90_pct_rank", label="xG %ile", type="number"),
                DatasetColumn(key="xa_per90_pct_rank", label="xA %ile", type="number"),
                DatasetColumn(key="progressive_passes_per90_pct_rank", label="Prog %ile", type="number"),
                DatasetColumn(key="minutes_played", label="Minutes", type="number"),
            ],
            rows=[
                {
                    "player_name": "Lionel Messi",
                    "npxg_per90": 0.65,
                    "xa_per90": 0.42,
                    "xg_per90_pct_rank": 96,
                    "xa_per90_pct_rank": 95,
                    "progressive_passes_per90_pct_rank": 92,
                    "minutes_played": 690,
                },
                {
                    "player_name": "Kylian Mbappé",
                    "npxg_per90": 0.72,
                    "xa_per90": 0.31,
                    "xg_per90_pct_rank": 98,
                    "xa_per90_pct_rank": 88,
                    "progressive_passes_per90_pct_rank": 74,
                    "minutes_played": 597,
                },
            ],
        )
        charts = validate_charts_against_datasets(
            [
                ChartSpec(
                    id="c_quad",
                    type="quadrant_scatter",
                    title="Attacking Threat vs Creation",
                    data_source="players_001",
                    x_key="npxg_per90",
                    y_key="xa_per90",
                    label_key="player_name",
                    size_key="minutes_played",
                    highlight_values=["Lionel Messi"],
                ),
                ChartSpec(
                    id="c_pizza",
                    type="pizza_chart",
                    title="Messi Percentile Profile",
                    data_source="players_001",
                    category_key="player_name",
                    value_keys=[
                        "xg_per90_pct_rank",
                        "xa_per90_pct_rank",
                        "progressive_passes_per90_pct_rank",
                    ],
                ),
            ],
            [ds],
        )
        self.assertEqual(len(charts), 2)

        summary = summarize_dataset_for_planner(ds)
        self.assertEqual(summary["row_count"], 2)
        self.assertEqual(len(summary["sample_rows"]), 2)
        npxg_col = next(c for c in summary["columns"] if c["key"] == "npxg_per90")
        self.assertEqual(npxg_col["min"], 0.65)
        self.assertEqual(npxg_col["max"], 0.72)

        with self.assertRaises(ChartValidationError):
            validate_charts_against_datasets(
                [
                    ChartSpec(
                        id="c_bad_net",
                        type="pass_network",
                        title="Missing secondary",
                        data_source="players_001",
                        secondary_data_source="does_not_exist",
                        x_key="npxg_per90",
                        y_key="xa_per90",
                        node_id_key="player_name",
                        source_key="a",
                        target_key="b",
                        weight_key="w",
                    )
                ],
                [ds],
            )

    def test_infers_and_validates_kpi_card_for_single_row(self) -> None:
        datasets, charts = build_visual_payload(
            ["total_goals"],
            [{"total_goals": 172}],
            title="Total Goals",
        )
        self.assertEqual(len(datasets), 1)
        self.assertEqual(len(charts), 1)
        self.assertEqual(charts[0].type, "kpi_card")
        self.assertEqual(charts[0].y_key, "total_goals")

        with self.assertRaises(ChartValidationError):
            validate_charts_against_datasets(
                [
                    ChartSpec(
                        id="bad_kpi",
                        type="kpi_card",
                        title="Bad KPI",
                        data_source=datasets[0].id,
                        y_key="nonexistent",
                    )
                ],
                datasets,
            )
