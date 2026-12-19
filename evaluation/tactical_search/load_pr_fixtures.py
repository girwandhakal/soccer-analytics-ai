"""Load synthetic PR golden tactical possessions using the canonical encoder client."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import psycopg

from data.ingestion.build_sequences import http_embedder, validate_vectors
from data.ingestion.db import resolve_dsn
from services.tactical_encoder.export_onnx import DIMENSION as TEXT_DIM, MODEL_VERSION as DEFAULT_MODEL_VERSION


DEFAULT_FIXTURES_PATH = Path(__file__).resolve().parent / "pr_golden_fixtures.json"
SPATIAL_DIM = 24


def normalize_spatial_vector(values: list[float]) -> np.ndarray:
    arr = np.asarray(values, dtype=np.float32).reshape(1, -1)
    if arr.shape != (1, SPATIAL_DIM) or not np.isfinite(arr).all():
        raise ValueError(f"Expected finite {SPATIAL_DIM}-dim vector, got shape {arr.shape}")
    norm = float(np.linalg.norm(arr))
    if norm <= 0.0:
        raise ValueError("Spatial vector norm must be positive")
    unit = arr / norm
    validate_vectors(unit, 1, SPATIAL_DIM)
    return unit[0]


def _format_vector(values: np.ndarray) -> str:
    return "[" + ",".join(f"{float(v):.8f}" for v in values) + "]"


def _minimal_event_sequence(item: dict[str, Any]) -> list[dict[str, Any]]:
    shot_event = (
        [
            {
                "event_id": f"{item['possession_uid']}-shot",
                "event_index": 2,
                "type_name": "Shot",
                "team_id": item["team_id"],
                "is_possession_team": True,
                "player_id": item["primary_player_id"],
                "player_name": item["primary_player_name"],
                "minute": item["start_minute"],
                "second": item["start_second"],
                "x": 108.0,
                "y": 40.0,
                "end_x": 120.0,
                "end_y": 40.0,
                "outcome_name": item["shot_outcome"],
                "xg": item["max_xg"],
            }
        ]
        if item["ended_in_shot"]
        else []
    )
    return [
        {
            "event_id": f"{item['possession_uid']}-pass",
            "event_index": 1,
            "type_name": "Pass",
            "team_id": item["team_id"],
            "is_possession_team": True,
            "player_id": item["involved_player_ids"][0],
            "player_name": "Fixture Passer",
            "minute": item["start_minute"],
            "second": item["start_second"],
            "x": 45.0,
            "y": 38.0,
            "end_x": 85.0,
            "end_y": 42.0,
            "outcome_name": None,
            "xg": None,
        },
        *shot_event,
    ]


def load_fixtures(
    fixtures_path: Path = DEFAULT_FIXTURES_PATH,
    *,
    dsn: str | None = None,
    encoder_url: str,
    model_version: str = DEFAULT_MODEL_VERSION,
) -> int:
    fixture = json.loads(fixtures_path.read_text(encoding="utf-8"))
    comp_id = fixture["competition_id"]
    season_id = fixture["season_id"]
    revision = fixture["dataset_revision"]
    feature_version = fixture["feature_schema_version"]
    possessions = fixture["possessions"]

    # Reuse production ETL embedder so fixture ingestion tests the same HTTP & lineage contract.
    text_embeddings = http_embedder(encoder_url, model_version)(
        [item["narrative_text"] for item in possessions]
    )
    validate_vectors(text_embeddings, len(possessions), TEXT_DIM)

    with psycopg.connect(resolve_dsn(dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO core.competition_editions
                    (competition_id, season_id, competition_name, season_name, country_name, source_revision)
                VALUES (%s, %s, 'FIFA World Cup', '2022', 'International', %s)
                ON CONFLICT (competition_id, season_id) DO UPDATE
                SET source_revision = EXCLUDED.source_revision
                """,
                (comp_id, season_id, revision),
            )
            for team in fixture["teams"]:
                cur.execute(
                    """
                    INSERT INTO core.teams (team_id, team_name)
                    VALUES (%s, %s)
                    ON CONFLICT (team_id) DO UPDATE SET team_name = EXCLUDED.team_name
                    """,
                    (team["team_id"], team["team_name"]),
                )
            for match in fixture["matches"]:
                cur.execute(
                    """
                    INSERT INTO core.matches (
                        match_id, competition_id, season_id, stage_id, stage_name, match_week,
                        match_date, home_team_id, away_team_id, home_score, away_score,
                        match_status, source_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'available', %s)
                    ON CONFLICT (match_id) DO UPDATE
                    SET stage_name = EXCLUDED.stage_name, source_revision = EXCLUDED.source_revision
                    """,
                    (
                        match["match_id"], comp_id, season_id, match["stage_id"],
                        match["stage_name"], match["match_week"], match["match_date"],
                        match["home_team_id"], match["away_team_id"],
                        match["home_score"], match["away_score"], revision,
                    ),
                )
            for item, text_vec in zip(possessions, text_embeddings, strict=True):
                spatial_vec = normalize_spatial_vector(item["spatial_vector"])
                cur.execute(
                    """
                    INSERT INTO ai.possession_embeddings (
                        possession_uid, competition_id, season_id, match_id, possession_id,
                        team_id, team_name, opponent_team_id, opponent_team_name,
                        stage_name, play_pattern, period, start_minute, start_second,
                        duration_sec, pass_count, progressive_pass_count,
                        ended_in_shot, ended_in_goal, shot_outcome, max_xg, has_360,
                        involved_player_ids, primary_player_id, primary_player_name,
                        narrative_text, event_sequence, text_embedding, spatial_vector,
                        model_version, feature_schema_version, dataset_revision
                    )
                    VALUES (
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s,
                        %s, %s::jsonb, %s::vector, %s::vector,
                        %s, %s, %s
                    )
                    ON CONFLICT (possession_uid) DO UPDATE SET
                        narrative_text = EXCLUDED.narrative_text,
                        event_sequence = EXCLUDED.event_sequence,
                        text_embedding = EXCLUDED.text_embedding,
                        spatial_vector = EXCLUDED.spatial_vector,
                        model_version = EXCLUDED.model_version,
                        dataset_revision = EXCLUDED.dataset_revision
                    """,
                    (
                        item["possession_uid"], comp_id, season_id, item["match_id"], item["possession_id"],
                        item["team_id"], item["team_name"], item["opponent_team_id"], item["opponent_team_name"],
                        item["stage_name"], item["play_pattern"], item["period"], item["start_minute"], item["start_second"],
                        item["duration_sec"], item["pass_count"], item["progressive_pass_count"],
                        item["ended_in_shot"], item["ended_in_goal"], item["shot_outcome"], item["max_xg"], item["has_360"],
                        item["involved_player_ids"], item["primary_player_id"], item["primary_player_name"],
                        item["narrative_text"], json.dumps(_minimal_event_sequence(item)),
                        _format_vector(text_vec), _format_vector(spatial_vec),
                        model_version, feature_version, revision,
                    ),
                )
        conn.commit()
    return len(possessions)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES_PATH)
    parser.add_argument("--dsn", help="Defaults to DATABASE_URL")
    parser.add_argument(
        "--encoder-url",
        default=os.getenv("BENTOML_ENCODER_URL", "http://127.0.0.1:3001"),
    )
    parser.add_argument(
        "--model-version",
        default=os.getenv("TACTICAL_EMBED_MODEL_VERSION", DEFAULT_MODEL_VERSION),
    )
    args = parser.parse_args(argv)
    count = load_fixtures(
        args.fixtures,
        dsn=args.dsn,
        encoder_url=args.encoder_url,
        model_version=args.model_version,
    )
    print(f"Loaded {count} synthetic tactical possession fixtures.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
