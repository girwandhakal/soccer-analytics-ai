"""Pure unit tests for xPass feature derivation, leakage checks, and hold-out guards."""

from __future__ import annotations

import math

import numpy as np
import pytest

from ml.build_xpass_dataset import assert_no_holdout_leakage, extract_passes_from_events
from ml.xpass_features import (
    FEATURE_NAMES,
    FORBIDDEN_LEAKAGE_COLUMNS,
    HOLDOUT_COMPETITION_ID,
    HOLDOUT_SEASON_ID,
    build_counterfactual_batch,
    classify_difficulty,
    derive_feature_vector,
    validate_pass_inputs,
)


def test_no_forbidden_columns_in_feature_schema() -> None:
    assert FORBIDDEN_LEAKAGE_COLUMNS.isdisjoint(FEATURE_NAMES)


def test_holdout_guard_blocks_wc2022_competition_and_match_overlap() -> None:
    with pytest.raises(ValueError, match="hold-out"):
        assert_no_holdout_leakage(((HOLDOUT_COMPETITION_ID, HOLDOUT_SEASON_ID),), [], set())

    with pytest.raises(ValueError, match="leakage"):
        assert_no_holdout_leakage(((43, 3),), [100, 3857254], {3857254})

    assert_no_holdout_leakage(((43, 3),), [100, 200], {3857254})


def test_derive_feature_vector_geometry_and_box_flags() -> None:
    vec = derive_feature_vector(
        start_x=72.0,
        start_y=34.0,
        end_x=104.0,
        end_y=46.0,
        under_pressure=True,
        height_name="Low Pass",
        is_cross=False,
    )
    assert vec.shape == (len(FEATURE_NAMES),)
    assert vec.dtype == np.float32
    by_name = dict(zip(FEATURE_NAMES, vec, strict=True))
    assert math.isclose(by_name["length"], math.hypot(32.0, 12.0), rel_tol=1e-5)
    assert by_name["ends_in_box"] == 1.0
    assert by_name["starts_in_box"] == 0.0
    assert by_name["under_pressure"] == 1.0
    assert by_name["is_low_pass"] == 1.0
    assert by_name["is_high_pass"] == 0.0
    assert by_name["is_cross"] == 0.0


def test_validate_pass_inputs_rejects_bad_coordinates_and_zero_length() -> None:
    with pytest.raises(ValueError, match="x coordinates"):
        validate_pass_inputs(start_x=-1, start_y=40, end_x=50, end_y=40, height_name="Ground Pass")
    with pytest.raises(ValueError, match="y coordinates"):
        validate_pass_inputs(start_x=40, start_y=40, end_x=50, end_y=85, height_name="Ground Pass")
    with pytest.raises(ValueError, match="distinct"):
        validate_pass_inputs(start_x=40, start_y=40, end_x=40, end_y=40, height_name="Ground Pass")
    with pytest.raises(ValueError, match="height_name"):
        validate_pass_inputs(start_x=40, start_y=40, end_x=50, end_y=40, height_name="Lobbed")


def test_extract_passes_from_events_filters_set_pieces_and_outcomes() -> None:
    events = [
        # Eligible completed open-play pass
        {
            "id": "e1",
            "type": {"name": "Pass"},
            "period": 1,
            "location": [40, 40],
            "under_pressure": True,
            "pass": {"end_location": [65, 45], "height": {"name": "Ground Pass"}},
        },
        # Eligible incomplete pass
        {
            "id": "e2",
            "type": {"name": "Pass"},
            "period": 2,
            "location": [70, 20],
            "pass": {"end_location": [105, 40], "outcome": {"name": "Incomplete"}, "height": {"name": "High Pass"}, "cross": True},
        },
        # Excluded corner kick
        {
            "id": "e3",
            "type": {"name": "Pass"},
            "period": 1,
            "location": [120, 0],
            "pass": {"end_location": [110, 40], "type": {"name": "Corner"}},
        },
        # Excluded shootout period
        {
            "id": "e4",
            "type": {"name": "Pass"},
            "period": 5,
            "location": [60, 40],
            "pass": {"end_location": [80, 40]},
        },
        # Excluded Injury Clearance outcome
        {
            "id": "e5",
            "type": {"name": "Pass"},
            "period": 1,
            "location": [60, 40],
            "pass": {"end_location": [80, 40], "outcome": {"name": "Injury Clearance"}},
        },
    ]
    rows = extract_passes_from_events(events, competition_id=43, season_id=3, match_id=9999)
    assert [row["event_id"] for row in rows] == ["e1", "e2"]
    assert [row["completed"] for row in rows] == [1, 0]
    assert rows[0]["under_pressure"] == 1.0
    assert rows[1]["is_cross"] == 1.0


def test_counterfactual_batch_and_difficulty_bands() -> None:
    batch, meta = build_counterfactual_batch(
        start_x=72.0,
        start_y=34.0,
        end_x=104.0,
        end_y=46.0,
        under_pressure=True,
        height_name="Low Pass",
        is_cross=True,
        neutral_length=15.0,
    )
    assert batch.shape == (1 + len(meta), len(FEATURE_NAMES))
    features = {item["feature"] for item in meta}
    assert {"length", "ends_in_box", "under_pressure", "height_name", "is_cross"}.issubset(features)

    assert classify_difficulty(0.90) == "Easy"
    assert classify_difficulty(0.70) == "Medium"
    assert classify_difficulty(0.50) == "Hard"
    assert classify_difficulty(0.25) == "Very Hard"


def test_counterfactual_batch_skips_zero_length_perturbations() -> None:
    batch, meta = build_counterfactual_batch(
        start_x=96.0,
        start_y=40.0,
        end_x=105.0,
        end_y=40.0,
        under_pressure=False,
        height_name="Ground Pass",
        is_cross=False,
        neutral_length=15.0,
    )
    # Row lengths must all stay strictly positive even when ends_in_box clamps end_x to 96.
    length_idx = FEATURE_NAMES.index("length")
    assert np.all(batch[:, length_idx] > 1e-6)
    assert "ends_in_box" not in {item["feature"] for item in meta}
