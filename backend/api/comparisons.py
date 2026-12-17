"""Deterministic comparisons over the published World Cup match facts."""

from bisect import bisect_left
from statistics import mean, median
from typing import Any

import psycopg
from psycopg.rows import dict_row

from backend.api.schemas import (
    ChartSpec, CohortBenchmark, ComparisonDeltaMetric, ComparisonEntity, ComparisonRequest,
    ComparisonResponse, DatasetColumn, DatasetProvenance, DatasetSpec, ReferenceLine,
)
from backend.api.visuals import validate_charts_against_datasets
from data.ingestion.db import resolve_dsn

METRICS = (
    ("xg", "xG", "xG/90"),
    ("npxg", "Non-penalty xG", "npxG/90"),
    ("xa", "xA", "xA/90"),
    ("goals", "Goals", "Goals/90"),
    ("shots", "Shots", "Shots/90"),
    ("progressive_passes", "Progressive passes", "Prog. passes/90"),
    ("tackles_interceptions", "Tackles + interceptions", "Tackles + int./90"),
)

ROLE_LABELS = {"GK": "Goalkeepers", "DF": "Defenders", "MF": "Midfielders", "FW": "Forwards"}


class ComparisonNotFound(ValueError):
    """A selected entity has no facts in the requested scope."""


def list_entities(search: str = "", dsn: str | None = None) -> dict[str, Any]:
    pattern = f"%{search.strip()}%"
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        players = conn.execute(
            """SELECT player_id, player_name, team_name, role_bucket, minutes_played
               FROM analytics.player_stats
               WHERE competition_id = 43 AND season_id = 106
                 AND (player_name ILIKE %s OR team_name ILIKE %s)
               ORDER BY player_name""",
            (pattern, pattern),
        ).fetchall()
        teams = conn.execute(
            """SELECT team_id, team_name, matches_played FROM analytics.team_stats
               WHERE competition_id = 43 AND season_id = 106 AND team_name ILIKE %s
               ORDER BY team_name""",
            (pattern,),
        ).fetchall()
    return {"players": players, "teams": teams}


def _facts_sql(mode: str) -> str:
    player = mode == "player"
    table = "player_match_stats" if player else "team_match_stats"
    entity_id = "player_id" if player else "team_id"
    entity_name = "player_name" if player else "team_name"
    role = "mode() WITHIN GROUP (ORDER BY role_bucket)" if player else "NULL::text"
    # Team facts have no playing time; each match contributes one 90-minute unit.
    minutes = "SUM(minutes_played)" if player else "90.0::double precision * COUNT(*)"
    counts = ", ".join(
        f"SUM({'goals_for' if key == 'goals' and not player else key}) AS {key}"
        for key, _, _ in METRICS
    )
    rates = ", ".join(
        f"90.0 * {key} / NULLIF(minutes_played, 0) AS {key}_per90"
        for key, _, _ in METRICS
    )
    ranks = ", ".join(
        f"PERCENT_RANK() OVER (ORDER BY {key}_per90) AS {key}_rank"
        for key, _, _ in METRICS
    )
    rank_fields = ", ".join(f"r.{key}_rank" for key, _, _ in METRICS)
    return f"""
        WITH facts AS (
            SELECT {entity_id} AS entity_id, MAX({entity_name}) AS entity_name,
                   MAX(team_name) AS team_name, {role} AS role_bucket,
                   COUNT(*) AS matches_played, {minutes} AS minutes_played, {counts}
            FROM analytics.{table}
            WHERE competition_id = 43 AND season_id = 106
              AND (%(stage)s = 'all'
                   OR (%(stage)s = 'group' AND stage_name = 'Group Stage')
                   OR (%(stage)s = 'knockout' AND stage_name <> 'Group Stage'))
            GROUP BY {entity_id}
        ), rates AS (
            SELECT facts.*, {rates} FROM facts
        ), eligible AS (
            SELECT * FROM rates
            WHERE minutes_played > 0 AND minutes_played >= %(minutes)s
              AND (%(role)s::text IS NULL OR role_bucket = %(role)s OR %(team)s)
        ), ranked AS (
            SELECT entity_id, {ranks} FROM eligible
        )
        SELECT rates.*, (eligible.entity_id IS NOT NULL) AS eligible, {rank_fields}
        FROM rates
        LEFT JOIN eligible USING (entity_id)
        LEFT JOIN ranked r USING (entity_id)
        ORDER BY rates.entity_name
    """


def _dataset(id: str, title: str, rows: list[dict[str, Any]], keys: list[str],
             coordinate_system: str | None = None, scope: str | None = None) -> DatasetSpec:
    strings = {"entity_name", "team_name", "player_name", "outcome_name", "event_id"}
    integers = {"entity_id", "minute", "period"}
    return DatasetSpec(
        id=id, title=title, rows=rows,
        columns=[DatasetColumn(key=k, label=k.replace("_", " ").title(),
                               type="string" if k in strings else "integer" if k in integers else "number")
                 for k in keys],
        provenance=DatasetProvenance(coordinate_system=coordinate_system, scope_note=scope),
    )


def _shots(conn: psycopg.Connection, request: ComparisonRequest, entity_id: int) -> DatasetSpec:
    key = "player_id" if request.mode == "player" else "team_id"
    rows = conn.execute(
        f"""SELECT event_id::text, player_name, location_x, location_y, end_location_x,
                   end_location_y, statsbomb_xg, outcome_name, minute, period
            FROM analytics.v_shots
            WHERE competition_id = 43 AND season_id = 106 AND {key} = %(id)s
              AND period <= 4
              AND (%(stage)s = 'all'
                   OR (%(stage)s = 'group' AND stage_name = 'Group Stage')
                   OR (%(stage)s = 'knockout' AND stage_name <> 'Group Stage'))
            ORDER BY match_date, minute, second, event_id""",
        {"id": entity_id, "stage": request.stage_scope},
    ).fetchall()
    keys = ["event_id", "player_name", "location_x", "location_y", "end_location_x",
            "end_location_y", "statsbomb_xg", "outcome_name", "minute", "period"]
    return _dataset(f"compare_shots_{entity_id}", "Shot locations", rows, keys, "StatsBomb 120x80",
                    f"Stage: {request.stage_scope}; shootouts excluded")


def _entity(row: dict[str, Any], nickname: str | None) -> ComparisonEntity:
    keys = [key for key, _, _ in METRICS]
    return ComparisonEntity(
        **{key: row[key] for key in ("entity_id", "entity_name", "team_name", "role_bucket",
                                     "matches_played", "minutes_played", "eligible")},
        nickname=nickname,
        totals={key: row[key] for key in keys},
        per90={key: row[f"{key}_per90"] for key in keys},
        percentiles={key: row[f"{key}_percentile"] for key in keys},
    )


def run_comparison(request: ComparisonRequest, dsn: str | None = None) -> ComparisonResponse:
    if request.entity_a_id == request.entity_b_id:
        raise ValueError("Choose two different entities.")
    role = None if request.role_bucket in (None, "all") else request.role_bucket
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        rows = conn.execute(_facts_sql(request.mode), {
            "stage": request.stage_scope, "minutes": request.min_minutes,
            "role": role, "team": request.mode == "team",
        }).fetchall()
        by_id = {r["entity_id"]: r for r in rows}
        if request.entity_a_id not in by_id or request.entity_b_id not in by_id:
            raise ComparisonNotFound("One or both entities have no matches in this stage.")
        a, b = by_id[request.entity_a_id], by_id[request.entity_b_id]
        shots_a = _shots(conn, request, request.entity_a_id)
        shots_b = _shots(conn, request, request.entity_b_id)
        nicknames = {}
        if request.mode == "player":
            nicknames = {
                row["player_id"]: row["player_nickname"]
                for row in conn.execute(
                    "SELECT player_id, player_nickname FROM core.players WHERE player_id IN (%s, %s)",
                    (request.entity_a_id, request.entity_b_id),
                ).fetchall()
            }

    cohort = [r for r in rows if r["eligible"]]
    if request.mode == "player":
        cohort_label = f"{ROLE_LABELS.get(role, role) or 'Players'} · ≥ {request.min_minutes} mins · {request.stage_scope}"
    else:
        threshold = f" · ≥ {request.min_minutes} mins" if request.min_minutes else ""
        cohort_label = f"Teams · 90 min/match{threshold} · {request.stage_scope}"
    means: dict[str, float | None] = {}
    medians: dict[str, float | None] = {}
    deltas: list[ComparisonDeltaMetric] = []
    for key, label, unit in METRICS:
        values = sorted(r[f"{key}_per90"] for r in cohort)
        means[key] = mean(values) if values else None
        medians[key] = median(values) if values else None
        for subject in (a, b):
            rank = subject[f"{key}_rank"]
            # Subjects below the threshold are positioned against the eligible peers.
            if rank is None and values and subject[f"{key}_per90"] is not None:
                rank = min(1.0, bisect_left(values, subject[f"{key}_per90"]) / max(1, len(values) - 1))
            subject[f"{key}_percentile"] = round(100 * rank, 2) if rank is not None else None
        va, vb = a[f"{key}_per90"], b[f"{key}_per90"]
        delta = va - vb if va is not None and vb is not None else None
        deltas.append(ComparisonDeltaMetric(
            key=key, label=label, unit=unit, value_a=va, value_b=vb, delta=delta,
            pct_diff=100 * delta / vb if delta is not None and vb else None, cohort_avg=means[key],
        ))

    scope = f"Cohort: {cohort_label} · n = {len(cohort)}"
    percentile_keys = [f"{key}_percentile" for key, _, _ in METRICS]
    radar = _dataset("compare_profile", "Percentile profiles",
                     [{k: r[k] for k in ["entity_name", *percentile_keys]} for r in (a, b)],
                     ["entity_name", *percentile_keys], scope=scope)
    for column, (_, label, _) in zip(radar.columns[1:], METRICS):
        column.label = label.replace("Tackles + interceptions", "Tackles + int.")
    scatter_keys = ["entity_id", "entity_name", "xg_per90", "shots_per90"]
    scatter = _dataset("compare_scatter", "Cohort shot production",
                       [{k: r[k] for k in scatter_keys} for r in rows
                        if r["eligible"] or r["entity_id"] in (request.entity_a_id, request.entity_b_id)],
                       scatter_keys, scope=scope)
    scatter.columns[2].label = "xG/90"
    scatter.columns[3].label = "Shots/90"
    common = {"cohort_label": cohort_label, "cohort_size": len(cohort)}
    charts = [
        ChartSpec(id="compare_radar", type="radar_chart", title="Percentile profiles", data_source=radar.id,
                  category_key="entity_name", value_keys=percentile_keys,
                  benchmark_values=[50] * len(percentile_keys) if cohort else [], **common),
        ChartSpec(id="compare_scatter", type="quadrant_scatter", title="Shot production", data_source=scatter.id,
                  x_key="shots_per90", y_key="xg_per90", label_key="entity_name",
                  highlight_values=[a["entity_name"], b["entity_name"]],
                  reference_lines=[ReferenceLine(axis="x", value=means["shots"], label="Cohort mean"),
                                   ReferenceLine(axis="y", value=means["xg"], label="Cohort mean")]
                  if cohort else [], **common),
        ChartSpec(id="compare_shots", type="dual_shot_map", title="Shot maps", data_source=shots_a.id,
                  secondary_data_source=shots_b.id, x_key="location_x", y_key="location_y",
                  size_key="statsbomb_xg", color_key="outcome_name", label_key="player_name",
                  pitch_mode="attacking_half", comparison_labels=[a["entity_name"], b["entity_name"]], **common),
    ]
    datasets = [radar, scatter, shots_a, shots_b]
    validate_charts_against_datasets(charts, datasets)
    return ComparisonResponse(
        entity_a=_entity(a, nicknames.get(request.entity_a_id)),
        entity_b=_entity(b, nicknames.get(request.entity_b_id)),
        cohort_label=cohort_label, cohort_size=len(cohort),
        benchmark=CohortBenchmark(cohort_label=cohort_label, cohort_size=len(cohort), means=means, medians=medians),
        deltas=deltas, shots_a=shots_a, shots_b=shots_b, cohort_scatter=scatter, datasets=datasets, charts=charts,
    )
