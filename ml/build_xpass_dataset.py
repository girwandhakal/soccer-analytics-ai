"""Extract open-play pass training data from hudl/open-data, excluding WC 2022."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
from typing import Any

import numpy as np

from ml.xpass_features import (
    CORE_COMPETITIONS,
    ELIGIBLE_INCOMPLETE_OUTCOMES,
    EXCLUDED_SET_PIECE_TYPES,
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
    HEIGHT_LEVELS,
    HOLDOUT_COMPETITION_ID,
    HOLDOUT_SEASON_ID,
    PITCH_LENGTH,
    PITCH_WIDTH,
    derive_feature_vector,
    file_sha256,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = PROJECT_ROOT / "open-data-master" / "open-data-master" / "data"
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "raw" / "xpass-train"
DEFAULT_HOLDOUT_INDEX = PROJECT_ROOT / "data" / "raw" / "world-cup-2022" / "matches" / "43" / "106.json"


def _git_sha(source_data_dir: Path) -> str:
    repo_dir = source_data_dir.parent
    result = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def load_holdout_match_ids(holdout_index: Path = DEFAULT_HOLDOUT_INDEX) -> set[int]:
    if not holdout_index.exists():
        raise FileNotFoundError(
            f"World Cup 2022 hold-out match index not found at {holdout_index}. "
            "Refusing to extract training data without verifying hold-out exclusion."
        )
    matches = json.loads(holdout_index.read_text(encoding="utf-8"))
    ids = {int(match["match_id"]) for match in matches}
    if not ids:
        raise ValueError(f"Hold-out match index at {holdout_index} is empty.")
    return ids


def assert_no_holdout_leakage(
    competitions: tuple[tuple[int, int], ...],
    match_ids: list[int],
    holdout_match_ids: set[int],
) -> None:
    if (HOLDOUT_COMPETITION_ID, HOLDOUT_SEASON_ID) in competitions:
        raise ValueError("World Cup 2022 (43, 106) is reserved as hold-out and cannot enter training.")
    overlap = set(match_ids) & holdout_match_ids
    if overlap:
        raise ValueError(f"Hold-out match_id leakage detected: {sorted(overlap)[:5]}")


def extract_passes_from_events(
    events: list[dict[str, Any]],
    *,
    competition_id: int,
    season_id: int,
    match_id: int,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for event in events:
        if (event.get("type") or {}).get("name") != "Pass":
            continue
        if int(event.get("period", 0)) >= 5:
            continue
        location = event.get("location")
        pass_obj = event.get("pass") or {}
        end_location = pass_obj.get("end_location")
        if not location or not end_location or len(location) < 2 or len(end_location) < 2:
            continue

        pass_type_name = (pass_obj.get("type") or {}).get("name")
        if pass_type_name in EXCLUDED_SET_PIECE_TYPES:
            continue

        outcome_name = (pass_obj.get("outcome") or {}).get("name")
        if outcome_name is None:
            completed = 1
        elif outcome_name in ELIGIBLE_INCOMPLETE_OUTCOMES:
            completed = 0
        else:
            continue

        start_x, start_y = float(location[0]), float(location[1])
        end_x, end_y = float(end_location[0]), float(end_location[1])
        if not (0.0 <= start_x <= PITCH_LENGTH and 0.0 <= start_y <= PITCH_WIDTH):
            continue
        if not (0.0 <= end_x <= PITCH_LENGTH and 0.0 <= end_y <= PITCH_WIDTH):
            continue
        if abs(end_x - start_x) <= 1e-6 and abs(end_y - start_y) <= 1e-6:
            continue

        height_name = (pass_obj.get("height") or {}).get("name") or "Ground Pass"
        if height_name not in HEIGHT_LEVELS:
            height_name = "Ground Pass"

        vec = derive_feature_vector(
            start_x=start_x,
            start_y=start_y,
            end_x=end_x,
            end_y=end_y,
            under_pressure=bool(event.get("under_pressure", False)),
            height_name=height_name,
            is_cross=bool(pass_obj.get("cross", False)),
        )
        row: dict[str, Any] = {
            "event_id": str(event["id"]),
            "match_id": int(match_id),
            "competition_id": int(competition_id),
            "season_id": int(season_id),
            "completed": int(completed),
        }
        for name, value in zip(FEATURE_NAMES, vec, strict=True):
            row[name] = float(value)
        rows.append(row)
    return rows


def build_dataset(
    source_data_dir: Path,
    output_dir: Path,
    competitions: tuple[tuple[int, int], ...] = CORE_COMPETITIONS,
    holdout_index: Path = DEFAULT_HOLDOUT_INDEX,
) -> dict[str, Any]:
    import pandas as pd

    holdout_ids = load_holdout_match_ids(holdout_index)
    assert_no_holdout_leakage(competitions, [], holdout_ids)

    catalog = json.loads((source_data_dir / "competitions.json").read_text(encoding="utf-8"))
    catalog_by_key = {(int(c["competition_id"]), int(c["season_id"])): c for c in catalog}

    match_records: list[tuple[int, int, int]] = []
    comp_manifest: list[dict[str, Any]] = []
    for comp_id, season_id in competitions:
        meta = catalog_by_key.get((comp_id, season_id))
        if meta is None:
            raise ValueError(f"Competition ({comp_id}, {season_id}) not found in competitions.json")
        if meta.get("competition_gender") != "male":
            raise ValueError(f"Expected male competition for ({comp_id}, {season_id}), got {meta.get('competition_gender')}")
        match_file = source_data_dir / "matches" / str(comp_id) / f"{season_id}.json"
        matches = json.loads(match_file.read_text(encoding="utf-8"))
        for match in matches:
            match_records.append((comp_id, season_id, int(match["match_id"])))
        comp_manifest.append(
            {
                "competition_id": comp_id,
                "season_id": season_id,
                "competition_name": meta["competition_name"],
                "season_name": meta["season_name"],
                "match_count": len(matches),
            }
        )

    all_match_ids = [mid for _, _, mid in match_records]
    assert_no_holdout_leakage(competitions, all_match_ids, holdout_ids)

    all_rows: list[dict[str, Any]] = []
    for comp_id, season_id, match_id in sorted(match_records, key=lambda item: item[2]):
        event_path = source_data_dir / "events" / f"{match_id}.json"
        if not event_path.exists():
            raise FileNotFoundError(f"Missing event file: {event_path}")
        events = json.loads(event_path.read_text(encoding="utf-8"))
        all_rows.extend(
            extract_passes_from_events(
                events,
                competition_id=comp_id,
                season_id=season_id,
                match_id=match_id,
            )
        )

    df = pd.DataFrame(all_rows)
    if df.empty:
        raise ValueError("No eligible open-play passes extracted.")
    for name in FEATURE_NAMES:
        df[name] = df[name].astype(np.float32)

    output_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = output_dir / "passes.parquet"
    df.to_parquet(parquet_path, index=False, compression="snappy")

    manifest = {
        "source_repo": "https://github.com/hudl/open-data",
        "source_commit_sha": _git_sha(source_data_dir),
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "feature_names": list(FEATURE_NAMES),
        "pass_scope": "open_play_only",
        "competitions": comp_manifest,
        "match_count": int(len(set(all_match_ids))),
        "pass_count": int(len(df)),
        "positive_rate": float(df["completed"].mean()),
        "neutral_length": float(df["length"].median()),
        "excluded_holdout": {
            "competition_id": HOLDOUT_COMPETITION_ID,
            "season_id": HOLDOUT_SEASON_ID,
            "match_ids_checked": len(holdout_ids),
        },
        "parquet_sha256": file_sha256(parquet_path),
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(
        f"Extracted {manifest['pass_count']:,} open-play passes across {manifest['match_count']} matches "
        f"(positive rate {manifest['positive_rate']:.3f}, median length {manifest['neutral_length']:.1f} yd) "
        f"to {parquet_path}"
    )
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    build_dataset(args.source, args.output)
