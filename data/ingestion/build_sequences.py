"""Build and publish tactical possession embeddings from the core tournament data."""

import argparse
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from itertools import groupby, islice
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import numpy as np
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from sklearn.preprocessing import StandardScaler

from data.ingestion.build_analytics import is_progressive_pass
from data.ingestion.db import PROJECT_ROOT, resolve_dsn, resolve_env
from services.tactical_encoder.export_onnx import DEFAULT_MODEL_DIR, DIMENSION, MODEL_VERSION


FEATURE_VERSION = "v1"
DEFAULT_SCALER = PROJECT_ROOT / "data" / "artifacts" / "sequence_scaler_v1.json"
BATCH_SIZE = 32
METRES_PER_YARD = 0.9144
ON_BALL = frozenset({"Pass", "Carry", "Dribble", "Shot", "Ball Recovery", "Interception", "Clearance", "Duel"})
RECOVERIES = frozenset({"Ball Recovery", "Interception", "Duel"})
FEATURES = (
    "start_x_norm", "start_y_norm", "end_x_norm", "end_y_norm", "net_dx", "abs_dy",
    "total_ball_distance", "directness", "duration_sec", "tempo_yps",
    "pass_count", "progressive_pass_count", "carry_count", "dribble_count",
    "mean_pass_length", "max_pass_length", "forward_pass_share",
    "cross_flag", "cutback_flag", "switch_or_through_flag", "pressure_share",
    "high_recovery_start", "defenders_ahead_at_end", "shot_xg_max",
)
FRAME_FEATURE = FEATURES.index("defenders_ahead_at_end")

EVENTS_SQL = """
    SELECT e.event_id::text AS event_id, e.match_id, e.possession, e.event_index,
           e.period, e.minute, e.second, EXTRACT(EPOCH FROM e.event_timestamp)::float AS clock,
           e.type_name, e.possession_team_id, e.team_id, e.player_id, player.player_name,
           e.play_pattern_name, e.under_pressure, e.counterpress,
           e.location_x AS x, e.location_y AS y,
           COALESCE(p.end_location_x, s.end_location_x,
                    (detail.payload->'end_location'->>0)::float) AS end_x,
           COALESCE(p.end_location_y, s.end_location_y,
                    (detail.payload->'end_location'->>1)::float) AS end_y,
           COALESCE(p.outcome_name, s.outcome_name, detail.payload->'outcome'->>'name') AS outcome_name,
           p.length AS pass_length, p.pass_type_name, p.is_cross, p.cut_back, p.switch, p.through_ball,
           s.statsbomb_xg AS xg, s.body_part_name, f.freeze_frame,
           m.competition_id, m.season_id, m.stage_name, m.source_revision, m.home_team_id,
           home.team_name AS home_team_name, away.team_name AS away_team_name, m.away_team_id
    FROM core.events e
    JOIN core.matches m USING (match_id)
    JOIN core.teams home ON home.team_id = m.home_team_id
    JOIN core.teams away ON away.team_id = m.away_team_id
    LEFT JOIN core.players player ON player.player_id = e.player_id
    LEFT JOIN core.passes p ON p.event_id = e.event_id
    LEFT JOIN core.shots s ON s.event_id = e.event_id
    LEFT JOIN core.event_360 f ON f.event_id = e.event_id AND e.type_name = ANY(%s)
    CROSS JOIN LATERAL (SELECT e.payload->replace(lower(e.type_name), ' ', '_') AS payload) detail
    WHERE e.period < 5 AND m.competition_id = %s AND m.season_id = %s
    ORDER BY e.match_id, e.possession, e.event_index
"""


@dataclass(frozen=True)
class Sequence:
    row: dict
    features: tuple[float, ...]


def orient(x: float | None, y: float | None, flip: bool) -> tuple[float | None, float | None]:
    if not flip:
        return x, y
    return (120 - x if x is not None else None, 80 - y if y is not None else None)


def oriented_event(event: dict, team_id: int) -> dict:
    same_team = event["team_id"] == team_id
    x, y = orient(event["x"], event["y"], not same_team)
    end_x, end_y = orient(event["end_x"], event["end_y"], not same_team)
    frame = [
        {
            "location": orient(*player["location"], not same_team),
            "teammate": player["teammate"] == same_team,
            "actor": player["actor"],
            "keeper": player["keeper"],
        }
        for player in event["freeze_frame"] or []
    ]
    return dict(
        event, x=x, y=y, end_x=end_x, end_y=end_y, freeze_frame=frame, is_possession_team=same_team
    )


def in_box(x: float, y: float) -> bool:
    return x >= 102 and 18 <= y <= 62


def zone(x: float, y: float) -> str:
    if in_box(x, y):
        third = "opponent box"
    elif in_box(120 - x, 80 - y):
        third = "own penalty box"
    else:
        third = ("defensive third", "middle third", "attacking third")[min(int(x // 40), 2)]
    lane = ("left wing", "left half-space", "central corridor", "right half-space", "right wing")
    return f"{third}, {lane[min(int(y // 16), 4)]}"


def has_location(event: dict) -> bool:
    return event["x"] is not None and event["y"] is not None


def frame_counts(event: dict) -> tuple[int, int, int]:
    defenders = [player["location"] for player in event["freeze_frame"] if not player["teammate"]]
    ahead = sum(x >= event["x"] for x, _ in defenders)
    return ahead, len(defenders) - ahead, sum(in_box(x, y) for x, y in defenders)


def sequence_from_events(events: list[dict]) -> Sequence | None:
    first = events[0]
    team_id = first["possession_team_id"]
    actions = [oriented_event(e, team_id) for e in events if e["type_name"] in ON_BALL]
    shots = [e for e in actions if e["type_name"] == "Shot"]
    if len(actions) < 2 and not shots:
        return None

    attack = [e for e in actions if e["is_possession_team"]]
    start, end = actions[0], actions[-1]
    located = [e for e in actions if has_location(e)]
    located_attack = [e for e in attack if has_location(e)]
    start_x, start_y = (located[0]["x"], located[0]["y"]) if located else (60.0, 40.0)
    end_ball = (located_attack or located or [None])[-1]
    end_x, end_y = (end_ball["x"], end_ball["y"]) if end_ball else (start_x, start_y)
    dx, dy = end_x - start_x, abs(end_y - start_y)

    passes = [e for e in attack if e["type_name"] == "Pass"]
    carries = [e for e in attack if e["type_name"] == "Carry"]
    dribbles = sum(e["type_name"] == "Dribble" for e in attack)
    lengths = [e["pass_length"] or 0.0 for e in passes]
    forward = sum(
        e["x"] is not None and e["end_x"] is not None and e["end_x"] > e["x"] for e in passes
    )
    progressive = sum(
        is_progressive_pass(e["x"], e["y"], e["end_x"], e["end_y"], e["outcome_name"], e["pass_type_name"])
        for e in passes if e["end_x"] is not None and e["end_y"] is not None
    )
    distance = sum(lengths) + sum(
        math.hypot(e["end_x"] - e["x"], e["end_y"] - e["y"])
        for e in carries if has_location(e) and e["end_x"] is not None and e["end_y"] is not None
    )
    # The match clock overlaps at stoppage time, so elapsed time uses the period clock.
    duration = max(0.0, end["clock"] - start["clock"])
    tempo = distance / max(duration, 1.0)
    team_events = [e for e in events if e["team_id"] == team_id]
    pressure = sum(e["under_pressure"] for e in team_events) / max(len(team_events), 1)
    counterpress = start["is_possession_team"] and start["counterpress"]
    high_recovery = (
        start["is_possession_team"] and start["x"] is not None and start["x"] >= 60
        and (start["type_name"] in RECOVERIES or counterpress)
    )
    cross = any(e["is_cross"] for e in passes)
    cutback = any(e["cut_back"] for e in passes)
    switch = any(e["switch"] for e in passes)
    through = any(e["through_ball"] for e in passes)

    framed_actions = [e for e in actions if e["freeze_frame"]]
    framed = [e for e in framed_actions if has_location(e)]
    key_frames = [e for e in framed if e["type_name"] in {"Pass", "Shot"}] or framed
    frame_context = [frame_counts(e) for e in key_frames]
    defenders_ahead = frame_counts(framed[-1])[0] if framed else math.nan

    goal_shots = [e for e in shots if e["outcome_name"] == "Goal"]
    shot = (goal_shots or shots or [None])[-1]
    own_goal = any(e["type_name"] == "Own Goal For" and e["team_id"] == team_id for e in events)
    max_xg = max((e["xg"] or 0.0 for e in shots), default=0.0)

    is_home = first["home_team_id"] == team_id
    team_name = first["home_team_name"] if is_home else first["away_team_name"]
    opponent = "away" if is_home else "home"
    pattern = first["play_pattern_name"] or "Unknown play pattern"
    start_zone, end_zone = zone(start_x, start_y), zone(end_x, end_y)
    narrative = [
        f"{team_name} {pattern.lower()} possession in {first['stage_name']} "
        f"({first['home_team_name']} vs {first['away_team_name']}, "
        f"P{start['period']} {start['minute']}:{start['second']:02d}–"
        f"{end['minute']}:{end['second']:02d}, {duration:.1f}s).",
        f"From {start_zone} to {end_zone}, {dx * METRES_PER_YARD:+.0f}m forward and "
        f"{dy * METRES_PER_YARD:.0f}m lateral.",
        f"{len(passes)} passes ({progressive} progressive), {len(carries)} carries, "
        f"{dribbles} dribbles, tempo {tempo:.1f} yd/s.",
    ]
    tags = [label for enabled, label in (
        (pattern == "From Counter", "counter-attack"),
        (high_recovery or counterpress, "high press turnover"),
        (through, "through ball"),
        (switch, "line-breaking switch"),
        (cross, "cross"),
        (cutback, "cut-back"),
        (pressure >= 0.4, "under heavy pressure"),
    ) if enabled]
    if tags:
        narrative.append("Tactical tags: " + ", ".join(tags) + ".")
    if frame_context:
        ahead, behind, inside = np.mean(frame_context, axis=0)
        narrative.append(
            f"360 context: {ahead:.1f} defenders ahead of the ball, "
            f"{behind:.1f} behind and {inside:.1f} in the penalty area on average."
        )
    if shot:
        narrative.append(
            f"Ended in {shot['outcome_name']} ({shot['body_part_name'] or 'body part unknown'}, "
            f"{shot['xg'] or 0:.2f} xG) by {shot['player_name'] or 'unknown player'}."
        )
    elif own_goal:
        narrative.append("Ended in an own goal.")
    elif any(
        (has_location(e) and in_box(e["x"], e["y"]))
        or (e["end_x"] is not None and e["end_y"] is not None and in_box(e["end_x"], e["end_y"]))
        for e in attack
    ):
        narrative.append("Ended in penalty box entry without shot.")
    else:
        narrative.append(f"Turnover / clearance in {end_zone}.")

    replay_keys = (
        "event_id", "event_index", "type_name", "team_id", "is_possession_team", "player_id",
        "player_name", "minute", "second", "x", "y", "end_x", "end_y", "outcome_name", "xg",
    )
    replay = [dict((key, e[key]) for key in replay_keys) for e in actions]
    framed_indices = (
        {framed_actions[0]["event_index"], framed_actions[-1]["event_index"]}
        if framed_actions else set()
    )
    for step, action in zip(replay, actions, strict=True):
        # Preserve the boundary frames and frames that explain decisive actions.
        if action["freeze_frame"] and (
            action["event_index"] in framed_indices or action["type_name"] == "Shot"
            or any(action[flag] for flag in ("is_cross", "cut_back", "switch", "through_ball"))
        ):
            step["freeze_frame"] = action["freeze_frame"]

    players = Counter(e["player_id"] for e in attack if e["player_id"] is not None)
    primary_id = players.most_common(1)[0][0] if players else None
    primary = shot or next((e for e in attack if e["player_id"] == primary_id), None)
    row = {
        "possession_uid": f"{start['match_id']}_{start['possession']}",
        "competition_id": first["competition_id"],
        "season_id": first["season_id"],
        "match_id": start["match_id"],
        "possession_id": start["possession"],
        "team_id": team_id,
        "team_name": team_name,
        "opponent_team_id": first[f"{opponent}_team_id"],
        "opponent_team_name": first[f"{opponent}_team_name"],
        "stage_name": first["stage_name"],
        "play_pattern": pattern,
        "period": start["period"],
        "start_minute": start["minute"],
        "start_second": start["second"],
        "duration_sec": duration,
        "pass_count": len(passes),
        "progressive_pass_count": progressive,
        "ended_in_shot": bool(shots),
        "ended_in_goal": bool(goal_shots) or own_goal,
        "shot_outcome": shot["outcome_name"] if shot else None,
        "max_xg": max_xg,
        "has_360": bool(framed_actions),
        "involved_player_ids": sorted({e["player_id"] for e in actions if e["player_id"] is not None}),
        "primary_player_id": primary["player_id"] if primary else None,
        "primary_player_name": primary["player_name"] if primary else None,
        "narrative_text": " ".join(narrative),
        "event_sequence": replay,
        "feature_schema_version": FEATURE_VERSION,
        "dataset_revision": first["source_revision"],
    }
    features = (
        start_x / 120, start_y / 80, end_x / 120, end_y / 80, dx / 120, dy / 80,
        distance, math.hypot(dx, dy) / max(distance, 1.0), duration, tempo,
        len(passes), progressive, len(carries), dribbles, sum(lengths) / max(len(passes), 1),
        max(lengths, default=0.0), forward / max(len(passes), 1), cross, cutback, switch or through,
        pressure, high_recovery, defenders_ahead, max_xg,
    )
    return Sequence(row, features)


def sequences_from_events(events: Iterable[dict]) -> Iterator[Sequence]:
    eligible = (e for e in events if e["period"] < 5)
    for _, possession in groupby(eligible, key=lambda e: (e["match_id"], e["possession"])):
        sequence = sequence_from_events(list(possession))
        if sequence:
            yield sequence


def fit_spatial_vectors(rows: list[tuple[float, ...]]) -> tuple[np.ndarray, dict]:
    if not rows:
        raise ValueError("No eligible possessions in the selected edition")
    values = np.asarray(rows, dtype=np.float32)
    frames = values[:, FRAME_FEATURE]
    observed = frames[~np.isnan(frames)]
    median = float(np.median(observed)) if observed.size else 0.0
    frames[np.isnan(frames)] = median
    scaler = StandardScaler()
    vectors = scaler.fit_transform(values)
    # A cohort-mean row has no direction; keep it indexable with a fixed unit vector.
    vectors[~vectors.any(axis=1), 0] = 1
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors, {
        "feature_names": list(FEATURES),
        "mean": scaler.mean_.tolist(),
        "scale": scaler.scale_.tolist(),
        "defenders_ahead_at_end_median": median,
        "sample_count": len(rows),
    }


def http_embedder(url: str, model_version: str) -> Callable[[list[str]], np.ndarray]:
    def embed(texts: list[str]) -> np.ndarray:
        request = Request(
            url.rstrip("/") + "/v1/embed",
            data=json.dumps({"texts": texts, "is_query": False, "normalize": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        for attempt in range(3):
            try:
                with urlopen(request, timeout=30) as response:
                    payload = json.load(response)
                break
            except (URLError, TimeoutError, ConnectionError) as error:
                if attempt == 2 or (
                    isinstance(error, HTTPError) and error.code not in {500, 502, 503, 504}
                ):
                    raise
                # Embedding is a read-only operation and a fresh connection can safely retry it.
                sleep(0.25 * 2**attempt)
        if payload["model_version"] != model_version or payload["dimension"] != DIMENSION:
            raise ValueError("Unexpected model version or embedding dimension from tactical encoder")
        return np.asarray(payload["embeddings"], dtype=np.float32)

    return embed


def validate_vectors(vectors: np.ndarray, rows: int, dimension: int) -> None:
    if (
        vectors.shape != (rows, dimension)
        or not np.isfinite(vectors).all()
        or not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, rtol=0, atol=1e-5)
    ):
        raise ValueError(f"Expected {rows} finite, unit-length vectors of dimension {dimension}")


def text_vectors_for_batch(
    conn: psycopg.Connection,
    rows: list[dict],
    embed: Callable[[list[str]], np.ndarray],
    model_version: str,
) -> np.ndarray:
    # The narrative and model version fully determine a document embedding.
    saved = {
        uid: json.loads(vector)
        for uid, vector in conn.execute(
            """SELECT e.possession_uid, e.text_embedding::text
               FROM ai.possession_embeddings e
               JOIN unnest(%s::text[], %s::text[]) AS batch(uid, narrative)
                 ON e.possession_uid = batch.uid AND e.narrative_text = batch.narrative
               WHERE e.model_version = %s""",
            ([row["possession_uid"] for row in rows], [row["narrative_text"] for row in rows], model_version),
        )
    }
    missing = [row for row in rows if row["possession_uid"] not in saved]
    if missing:
        vectors = embed([row["narrative_text"] for row in missing])
        validate_vectors(vectors, len(missing), DIMENSION)
        saved.update(
            (row["possession_uid"], vector.tolist())
            for row, vector in zip(missing, vectors, strict=True)
        )
    return np.asarray([saved[row["possession_uid"]] for row in rows], dtype=np.float32)


def upsert_batch(conn: psycopg.Connection, rows: list[dict]) -> None:
    columns = list(rows[0])
    values = [
        dict(
            row,
            event_sequence=Jsonb(row["event_sequence"]),
            text_embedding=json.dumps(row["text_embedding"], allow_nan=False),
            spatial_vector=json.dumps(row["spatial_vector"], allow_nan=False),
        )
        for row in rows
    ]
    placeholders = [
        sql.SQL("{}::vector").format(sql.Placeholder(name))
        if name in {"text_embedding", "spatial_vector"} else sql.Placeholder(name)
        for name in columns
    ]
    query = sql.SQL("""
        INSERT INTO ai.possession_embeddings ({columns}) VALUES ({values})
        ON CONFLICT (possession_uid) DO UPDATE SET {updates}
        WHERE ({existing}) IS DISTINCT FROM ({incoming})
    """).format(
        columns=sql.SQL(", ").join(map(sql.Identifier, columns)),
        values=sql.SQL(", ").join(placeholders),
        updates=sql.SQL(", ").join(
            sql.SQL("{} = {}").format(sql.Identifier(name), sql.Identifier("excluded", name))
            for name in columns[1:]
        ),
        existing=sql.SQL(", ").join(sql.Identifier("possession_embeddings", name) for name in columns[1:]),
        incoming=sql.SQL(", ").join(sql.Identifier("excluded", name) for name in columns[1:]),
    )
    with conn.cursor() as cursor:
        cursor.executemany(query, values)


def backfill(
    dsn: str,
    embed: Callable[[list[str]], np.ndarray],
    scaler_path: Path = DEFAULT_SCALER,
    *,
    competition_id: int = 43,
    season_id: int = 106,
    model_version: str = MODEL_VERSION,
) -> int:
    revisions: set[str] = set()
    features: list[tuple[float, ...]] = []
    seen: list[str] = []
    temporary_path = None
    try:
        with psycopg.connect(dsn) as conn, TemporaryFile(mode="w+t", encoding="utf-8") as spool:
            # Serialize publishers for the same edition while keeping inference failures atomic.
            conn.execute("SELECT pg_advisory_lock(%s, %s)", (competition_id, season_id))
            with conn.cursor(name="tactical_possessions", row_factory=dict_row) as events:
                events.itersize = 2000
                events.execute(EVENTS_SQL, (sorted(ON_BALL), competition_id, season_id))
                # Spool replay payloads while keeping only the small feature matrix in memory.
                for sequence in sequences_from_events(events):
                    revisions.add(sequence.row["dataset_revision"])
                    features.append(sequence.features)
                    spool.write(json.dumps(sequence.row, ensure_ascii=False, allow_nan=False) + "\n")
            if len(revisions) > 1:
                raise ValueError("The selected edition contains multiple source revisions")
            spatial, scaler = fit_spatial_vectors(features)
            validate_vectors(spatial, len(features), len(FEATURES))

            spool.seek(0)
            batch_source = zip(map(json.loads, spool), spatial, strict=True)
            while batch := list(islice(batch_source, BATCH_SIZE)):
                text_vectors = text_vectors_for_batch(conn, [row for row, _ in batch], embed, model_version)
                validate_vectors(text_vectors, len(batch), DIMENSION)
                rows = []
                for (row, spatial_vector), text_vector in zip(batch, text_vectors, strict=True):
                    rows.append(dict(
                        row, spatial_vector=spatial_vector.tolist(),
                        text_embedding=text_vector.tolist(), model_version=model_version,
                    ))
                    seen.append(row["possession_uid"])
                upsert_batch(conn, rows)

            conn.execute(
                """DELETE FROM ai.possession_embeddings WHERE competition_id = %s AND season_id = %s
                   AND NOT (possession_uid = ANY(%s))""",
                (competition_id, season_id, seen),
            )
            scaler.update(
                competition_id=competition_id, season_id=season_id,
                feature_schema_version=FEATURE_VERSION, dataset_revision=revisions.pop(),
            )
            scaler_path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                dir=scaler_path.parent, mode="w", encoding="utf-8", newline="\n", delete=False
            ) as file:
                temporary_path = Path(file.name)
                file.write(json.dumps(scaler, indent=2, allow_nan=False) + "\n")
            conn.commit()
            # Replace atomically so a reader never observes a partially written scaler.
            temporary_path.replace(scaler_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return len(seen)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", help="Defaults to DATABASE_URL")
    parser.add_argument("--competition-id", type=int, default=43)
    parser.add_argument("--season-id", type=int, default=106)
    parser.add_argument("--scaler-path", type=Path, default=DEFAULT_SCALER)
    parser.add_argument("--offline-onnx", action="store_true", help="Use local ONNX artifacts")
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    args = parser.parse_args(argv)

    version = resolve_env("TACTICAL_EMBED_MODEL_VERSION", MODEL_VERSION)
    if args.offline_onnx:
        from services.tactical_encoder.service import OnnxEncoder, normalize_embeddings

        encoder = OnnxEncoder(args.model_dir)
        if version != encoder.version:
            raise ValueError("Configured model version differs from the offline artifact")

        def embed(texts: list[str]) -> np.ndarray:
            return normalize_embeddings(encoder.encode(texts))
    else:
        embed = http_embedder(resolve_env("BENTOML_ENCODER_URL", "http://127.0.0.1:3001"), version)

    count = backfill(
        resolve_dsn(args.dsn), embed, args.scaler_path, competition_id=args.competition_id,
        season_id=args.season_id, model_version=version,
    )
    print(f"Published {count:,} tactical possessions for {args.competition_id}/{args.season_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
