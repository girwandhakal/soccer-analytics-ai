"""Shared xPass feature schema, derivation, and counterfactual helpers."""

from __future__ import annotations

from hashlib import file_digest
import math
from pathlib import Path
from typing import Any

import numpy as np

FEATURE_SCHEMA_VERSION = "v1"
MODEL_NAME = "soccer-xpass"
HOLDOUT_COMPETITION_ID = 43
HOLDOUT_SEASON_ID = 106

PITCH_LENGTH = 120.0
PITCH_WIDTH = 80.0
GOAL_X = 120.0
GOAL_Y = 40.0

HEIGHT_LEVELS = ("Ground Pass", "Low Pass", "High Pass")
EXCLUDED_SET_PIECE_TYPES = frozenset(
    {"Free Kick", "Corner", "Throw-in", "Goal Kick", "Kick Off"}
)
ELIGIBLE_INCOMPLETE_OUTCOMES = frozenset({"Incomplete", "Out", "Pass Offside"})

FORBIDDEN_LEAKAGE_COLUMNS = frozenset(
    {
        "outcome_name",
        "recipient_id",
        "deflected",
        "miscommunication",
        "shot_assist",
        "goal_assist",
        "assisted_shot_id",
        "player_id",
        "team_id",
    }
)

FEATURE_NAMES = (
    "start_x",
    "start_y",
    "end_x",
    "end_y",
    "length",
    "dx",
    "abs_dy",
    "sin_angle",
    "cos_angle",
    "dist_to_goal_start",
    "dist_to_goal_end",
    "dist_to_sideline_end",
    "starts_in_box",
    "ends_in_box",
    "starts_in_own_box",
    "crosses_halfway",
    "under_pressure",
    "is_low_pass",
    "is_high_pass",
    "is_cross",
)

BASELINE_FEATURES = ("length", "sin_angle", "cos_angle")
BASELINE_INDICES = tuple(FEATURE_NAMES.index(name) for name in BASELINE_FEATURES)

DIFFICULTY_BANDS = (
    {"label": "Easy", "min": 0.85, "max": 1.0},
    {"label": "Medium", "min": 0.60, "max": 0.85},
    {"label": "Hard", "min": 0.40, "max": 0.60},
    {"label": "Very Hard", "min": 0.0, "max": 0.40},
)

CORE_COMPETITIONS: tuple[tuple[int, int], ...] = (
    (43, 3),    # FIFA World Cup 2018
    (55, 43),   # UEFA Euro 2020
    (55, 282),  # UEFA Euro 2024
    (223, 282), # Copa America 2024
    (9, 27),    # 1. Bundesliga 2015/2016
    (9, 281),   # 1. Bundesliga 2023/2024
)

# Assert at import time that no forbidden column can sneak into FEATURE_NAMES.
assert FORBIDDEN_LEAKAGE_COLUMNS.isdisjoint(FEATURE_NAMES)


def file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def extract_positive_probs(onnx_outputs: list[Any]) -> np.ndarray:
    """Return class-1 probabilities from ONNX Runtime outputs (zipmap=False)."""
    probs = np.asarray(onnx_outputs[1] if len(onnx_outputs) > 1 else onnx_outputs[0], dtype=np.float32)
    if probs.ndim == 2 and probs.shape[1] == 2:
        return probs[:, 1]
    return probs.reshape(-1)


def _in_opponent_box(x: float, y: float) -> bool:
    return x >= 102.0 and 18.0 <= y <= 62.0


def _in_own_box(x: float, y: float) -> bool:
    return x <= 18.0 and 18.0 <= y <= 62.0


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def validate_pass_inputs(
    *,
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
    height_name: str,
) -> None:
    if not (0.0 <= start_x <= PITCH_LENGTH and 0.0 <= end_x <= PITCH_LENGTH):
        raise ValueError("Pass x coordinates must be within [0, 120].")
    if not (0.0 <= start_y <= PITCH_WIDTH and 0.0 <= end_y <= PITCH_WIDTH):
        raise ValueError("Pass y coordinates must be within [0, 80].")
    if height_name not in HEIGHT_LEVELS:
        raise ValueError(f"Unsupported height_name {height_name!r}; expected one of {HEIGHT_LEVELS}.")
    if math.hypot(end_x - start_x, end_y - start_y) <= 1e-6:
        raise ValueError("Pass start and end coordinates must be distinct.")


def derive_feature_vector(
    *,
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
    under_pressure: bool = False,
    height_name: str = "Ground Pass",
    is_cross: bool = False,
) -> np.ndarray:
    """Derive the canonical float32 xPass feature vector for one open-play pass."""
    dx = float(end_x - start_x)
    dy = float(end_y - start_y)
    length = math.hypot(dx, dy)
    angle = math.atan2(dy, dx)
    return np.asarray(
        [
            float(start_x),
            float(start_y),
            float(end_x),
            float(end_y),
            length,
            dx,
            abs(dy),
            math.sin(angle),
            math.cos(angle),
            math.hypot(GOAL_X - start_x, GOAL_Y - start_y),
            math.hypot(GOAL_X - end_x, GOAL_Y - end_y),
            min(float(end_y), PITCH_WIDTH - float(end_y)),
            1.0 if _in_opponent_box(start_x, start_y) else 0.0,
            1.0 if _in_opponent_box(end_x, end_y) else 0.0,
            1.0 if _in_own_box(start_x, start_y) else 0.0,
            1.0 if (start_x < 60.0 <= end_x) or (end_x < 60.0 <= start_x) else 0.0,
            1.0 if under_pressure else 0.0,
            1.0 if height_name == "Low Pass" else 0.0,
            1.0 if height_name == "High Pass" else 0.0,
            1.0 if is_cross else 0.0,
        ],
        dtype=np.float32,
    )


def derive_features_dict(
    *,
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
    under_pressure: bool = False,
    height_name: str = "Ground Pass",
    is_cross: bool = False,
) -> dict[str, float]:
    vec = derive_feature_vector(
        start_x=start_x,
        start_y=start_y,
        end_x=end_x,
        end_y=end_y,
        under_pressure=under_pressure,
        height_name=height_name,
        is_cross=is_cross,
    )
    return {name: round(float(val), 4) for name, val in zip(FEATURE_NAMES, vec, strict=True)}


def classify_difficulty(probability: float) -> str:
    if probability >= 0.85:
        return "Easy"
    if probability >= 0.60:
        return "Medium"
    if probability >= 0.40:
        return "Hard"
    return "Very Hard"


def build_counterfactual_batch(
    *,
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
    under_pressure: bool,
    height_name: str,
    is_cross: bool,
    neutral_length: float = 15.0,
) -> tuple[np.ndarray, list[dict[str, Any]]]:
    """Return [primary, ...counterfactuals] matrix and metadata for local attribution.

    Each counterfactual resets one intuitive factor to its neutral baseline so the
    probability delta (primary - counterfactual) is model-faithful with zero extra deps.
    """
    rows: list[np.ndarray] = []
    meta: list[dict[str, Any]] = []

    def _add_primary() -> None:
        rows.append(
            derive_feature_vector(
                start_x=start_x,
                start_y=start_y,
                end_x=end_x,
                end_y=end_y,
                under_pressure=under_pressure,
                height_name=height_name,
                is_cross=is_cross,
            )
        )

    def _add_cf(
        feature: str,
        label: str,
        value: float,
        *,
        cf_end_x: float = end_x,
        cf_end_y: float = end_y,
        cf_pressure: bool = under_pressure,
        cf_height: str = height_name,
        cf_cross: bool = is_cross,
    ) -> None:
        # Skip degenerate counterfactuals that collapse start and end onto the same point.
        if math.hypot(cf_end_x - start_x, cf_end_y - start_y) <= 1e-6:
            return
        rows.append(
            derive_feature_vector(
                start_x=start_x,
                start_y=start_y,
                end_x=cf_end_x,
                end_y=cf_end_y,
                under_pressure=cf_pressure,
                height_name=cf_height,
                is_cross=cf_cross,
            )
        )
        meta.append({"feature": feature, "label": label, "value": value})

    _add_primary()

    dx = end_x - start_x
    dy = end_y - start_y
    length = math.hypot(dx, dy)
    if abs(length - neutral_length) >= 2.0 and length > 1e-6:
        ux, uy = dx / length, dy / length
        _add_cf(
            "length",
            f"Distance ({length:.1f} yd)",
            round(length, 1),
            cf_end_x=_clamp(start_x + ux * neutral_length, 0.0, PITCH_LENGTH),
            cf_end_y=_clamp(start_y + uy * neutral_length, 0.0, PITCH_WIDTH),
        )

    if _in_opponent_box(end_x, end_y):
        _add_cf("ends_in_box", "Into penalty box", 1.0, cf_end_x=min(end_x, 96.0))

    if under_pressure:
        _add_cf("under_pressure", "Under pressure", 1.0, cf_pressure=False)

    if height_name != "Ground Pass":
        _add_cf("height_name", height_name, 1.0, cf_height="Ground Pass")

    if is_cross:
        _add_cf("is_cross", "Cross", 1.0, cf_cross=False)

    if abs(dx) >= 8.0:
        cf_dy = math.copysign(min(max(length, 1.0), 40.0), dy if dy != 0 else 1.0)
        _add_cf(
            "dx",
            "Forward pass" if dx > 0 else "Backward pass",
            round(dx, 1),
            cf_end_x=_clamp(start_x, 0.0, PITCH_LENGTH),
            cf_end_y=_clamp(start_y + cf_dy, 0.0, PITCH_WIDTH),
        )

    if min(end_y, PITCH_WIDTH - end_y) <= 12.0:
        _add_cf(
            "end_zone",
            "Near sideline",
            round(min(end_y, PITCH_WIDTH - end_y), 1),
            cf_end_y=40.0,
        )

    return np.vstack(rows).astype(np.float32), meta
