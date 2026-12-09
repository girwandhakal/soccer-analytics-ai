"""Deterministic spatial and match-flow analytics tools backed by analytics.* views."""

from typing import Any

from backend.api.schemas import (
    ChartSpec,
    DatasetColumn,
    DatasetProvenance,
    DatasetSpec,
    ReferenceLine,
)
from backend.api.visuals import build_visual_payload
from backend.sql.executor import execute_readonly_sql


def _stage_clause(stage_filter: str, params: dict[str, Any], prefix: str = "") -> str:
    col = f"{prefix}stage_name"
    if stage_filter == "group":
        return f" AND {col} = 'Group Stage'"
    if stage_filter == "knockout":
        return f" AND {col} <> 'Group Stage'"
    if stage_filter not in {"", "all", "keep"}:
        params["stage_name"] = stage_filter
        return f" AND {col} = %(stage_name)s"
    return ""


def _build_dataset(
    dataset_id: str,
    title: str,
    columns: list[str],
    rows: list[dict[str, Any]],
    *,
    coordinate_system: str | None = None,
    scope_note: str | None = None,
    generated_sql: str | None = None,
    truncated: bool = False,
) -> DatasetSpec:
    """Build a typed DatasetSpec using the shared column type inference helper."""
    if rows:
        datasets, _ = build_visual_payload(
            columns,
            rows,
            title=title,
            generated_sql=generated_sql,
            truncated=truncated,
        )
        ds = datasets[0]
        ds.id = dataset_id
        ds.provenance.coordinate_system = coordinate_system
        ds.provenance.scope_note = scope_note
        return ds

    return DatasetSpec(
        id=dataset_id,
        title=title,
        columns=[DatasetColumn(key=c, label=c.replace("_", " ").title(), type="string") for c in columns],
        rows=[],
        provenance=DatasetProvenance(
            generated_sql=generated_sql,
            truncated=truncated,
            coordinate_system=coordinate_system,
            scope_note=scope_note,
        ),
    )


def generate_shot_map(
    *,
    match_id: int | None = None,
    team_id: int | None = None,
    player_id: int | None = None,
    stage_filter: str = "all",
    include_shootout: bool = False,
    dataset_id: str = "shot_map_001",
    dsn: str | None = None,
) -> tuple[DatasetSpec, ChartSpec]:
    """Query analytics.v_shots and return a normalized StatsBomb 120x80 shot-map dataset and spec."""
    params: dict[str, Any] = {}
    clauses = ["competition_id = 43", "season_id = 106"]
    if not include_shootout:
        clauses.append("period < 5")
    if match_id is not None:
        params["match_id"] = match_id
        clauses.append("match_id = %(match_id)s")
    if team_id is not None:
        params["team_id"] = team_id
        clauses.append("team_id = %(team_id)s")
    if player_id is not None:
        params["player_id"] = player_id
        clauses.append("player_id = %(player_id)s")

    where_sql = " AND ".join(clauses) + _stage_clause(stage_filter, params)
    sql = f"""
        SELECT
            event_id,
            match_id,
            stage_name,
            team_id,
            team_name,
            player_id,
            player_name,
            period,
            minute,
            second,
            location_x,
            location_y,
            end_location_x,
            end_location_y,
            statsbomb_xg,
            outcome_name,
            shot_type_name,
            body_part_name,
            technique_name,
            is_goal
        FROM analytics.v_shots
        WHERE {where_sql}
          AND location_x IS NOT NULL
          AND location_y IS NOT NULL
        ORDER BY match_id, period, minute, second, event_id
        LIMIT 500
    """
    result = execute_readonly_sql(sql, params=params, dsn=dsn, max_rows=500)
    total_xg = sum(float(r.get("statsbomb_xg") or 0.0) for r in result.rows)
    goals = sum(1 for r in result.rows if r.get("is_goal"))
    scope_note = f"{len(result.rows)} shots · {goals} goals · {total_xg:.2f} xG"

    ds = _build_dataset(
        dataset_id,
        "Shot Map",
        result.columns,
        result.rows,
        coordinate_system="statsbomb_120x80",
        scope_note=scope_note,
        generated_sql=result.sql,
        truncated=result.truncated,
    )
    chart = ChartSpec(
        id="chart_shot_map",
        type="shot_map",
        title="Shot Map",
        subtitle=scope_note,
        data_source=ds.id,
        x_key="location_x",
        y_key="location_y",
        x2_key="end_location_x",
        y2_key="end_location_y",
        size_key="statsbomb_xg",
        color_key="outcome_name",
        label_key="player_name",
        category_key="team_name",
        pitch_mode="attacking_half",
    )
    return ds, chart


def generate_pass_network(
    *,
    match_id: int,
    team_id: int,
    min_passes: int = 3,
    before_first_sub: bool = True,
    dsn: str | None = None,
) -> tuple[list[DatasetSpec], ChartSpec]:
    """Compute average player pass-origin positions and directed completed-pass edges."""
    params: dict[str, Any] = {
        "match_id": match_id,
        "team_id": team_id,
        "min_passes": min_passes,
    }
    sub_cte = ""
    sub_filter = ""
    if before_first_sub:
        sub_cte = """
        first_sub AS (
            SELECT COALESCE(MIN(minute * 60 + second), 999999) AS cutoff_sec
            FROM analytics.v_match_timeline
            WHERE match_id = %(match_id)s
              AND team_id = %(team_id)s
              AND type_name = 'Substitution'
              AND period < 5
        ),
        """
        sub_filter = "AND (p.minute * 60 + p.second) < (SELECT cutoff_sec FROM first_sub)"

    nodes_sql = f"""
        WITH {sub_cte}
        eligible_passes AS (
            SELECT
                p.player_id,
                p.player_name,
                p.location_x,
                p.location_y,
                p.is_progressive
            FROM analytics.v_passes AS p
            WHERE p.match_id = %(match_id)s
              AND p.team_id = %(team_id)s
              AND p.period < 5
              AND p.is_completed = TRUE
              AND p.pass_type_name IS NULL
              AND p.location_x IS NOT NULL
              AND p.location_y IS NOT NULL
              {sub_filter}
        )
        SELECT
            player_id,
            player_name,
            ROUND(AVG(location_x)::numeric, 2)::double precision AS avg_x,
            ROUND(AVG(location_y)::numeric, 2)::double precision AS avg_y,
            COUNT(*)::integer AS passes_count,
            SUM(CASE WHEN is_progressive THEN 1 ELSE 0 END)::integer AS progressive_passes
        FROM eligible_passes
        GROUP BY player_id, player_name
        ORDER BY passes_count DESC, player_id
        LIMIT 30
    """
    edges_sql = f"""
        WITH {sub_cte}
        eligible_passes AS (
            SELECT
                p.player_id,
                p.player_name,
                p.recipient_id,
                p.recipient_name,
                p.is_progressive
            FROM analytics.v_passes AS p
            WHERE p.match_id = %(match_id)s
              AND p.team_id = %(team_id)s
              AND p.period < 5
              AND p.is_completed = TRUE
              AND p.pass_type_name IS NULL
              AND p.recipient_id IS NOT NULL
              {sub_filter}
        )
        SELECT
            player_id,
            player_name,
            recipient_id,
            recipient_name,
            COUNT(*)::integer AS pass_count,
            SUM(CASE WHEN is_progressive THEN 1 ELSE 0 END)::integer AS progressive_count
        FROM eligible_passes
        GROUP BY player_id, player_name, recipient_id, recipient_name
        HAVING COUNT(*) >= %(min_passes)s
        ORDER BY pass_count DESC, player_id, recipient_id
        LIMIT 200
    """
    nodes_res = execute_readonly_sql(nodes_sql, params=params, dsn=dsn, max_rows=30)
    edges_res = execute_readonly_sql(edges_sql, params=params, dsn=dsn, max_rows=200)

    scope_note = (
        f"Open-play completed passes · edge threshold ≥ {min_passes}"
        + (" · pre-first-sub" if before_first_sub else "")
    )
    nodes_ds = _build_dataset(
        "pass_network_nodes_001",
        "Pass Network Nodes",
        nodes_res.columns,
        nodes_res.rows,
        coordinate_system="statsbomb_120x80",
        scope_note=scope_note,
        generated_sql=nodes_res.sql,
    )
    edges_ds = _build_dataset(
        "pass_network_edges_001",
        "Pass Network Edges",
        edges_res.columns,
        edges_res.rows,
        coordinate_system="statsbomb_120x80",
        scope_note=scope_note,
        generated_sql=edges_res.sql,
    )
    chart = ChartSpec(
        id="chart_pass_network",
        type="pass_network",
        title="Passing Network",
        subtitle=scope_note,
        data_source=nodes_ds.id,
        secondary_data_source=edges_ds.id,
        x_key="avg_x",
        y_key="avg_y",
        node_id_key="player_id",
        size_key="passes_count",
        label_key="player_name",
        source_key="player_id",
        target_key="recipient_id",
        weight_key="pass_count",
        pitch_mode="full",
    )
    return [nodes_ds, edges_ds], chart


def generate_xg_race(
    *,
    match_id: int,
    dsn: str | None = None,
) -> tuple[DatasetSpec, ChartSpec]:
    """Compute cumulative xG by minute per team for a match (period < 5)."""
    sql = """
        SELECT
            team_name,
            period,
            minute,
            second,
            player_name,
            statsbomb_xg,
            outcome_name,
            is_goal
        FROM analytics.v_shots
        WHERE match_id = %(match_id)s
          AND period < 5
        ORDER BY period, minute, second, event_id
        LIMIT 200
    """
    res = execute_readonly_sql(sql, params={"match_id": match_id}, dsn=dsn, max_rows=200)

    teams: list[str] = []
    for r in res.rows:
        t = str(r["team_name"])
        if t not in teams:
            teams.append(t)

    cum_by_team: dict[str, float] = {t: 0.0 for t in teams}
    race_rows: list[dict[str, Any]] = [
        {
            "minute": 0,
            "team_name": t,
            "cum_xg": 0.0,
            "shot_xg": 0.0,
            "player_name": None,
            "outcome_name": None,
            "is_goal": False,
        }
        for t in teams
    ]
    max_minute = 90
    for r in res.rows:
        t = str(r["team_name"])
        xg = float(r.get("statsbomb_xg") or 0.0)
        minute = int(r.get("minute") or 0)
        max_minute = max(max_minute, minute)
        cum_by_team[t] = round(cum_by_team[t] + xg, 4)
        race_rows.append(
            {
                "minute": minute,
                "team_name": t,
                "cum_xg": cum_by_team[t],
                "shot_xg": round(xg, 4),
                "player_name": r.get("player_name"),
                "outcome_name": r.get("outcome_name"),
                "is_goal": bool(r.get("is_goal")),
            }
        )

    for t in teams:
        race_rows.append(
            {
                "minute": max_minute,
                "team_name": t,
                "cum_xg": cum_by_team[t],
                "shot_xg": 0.0,
                "player_name": None,
                "outcome_name": None,
                "is_goal": False,
            }
        )

    summary_parts = [f"{t} {cum_by_team[t]:.2f} xG" for t in teams]
    scope_note = " vs ".join(summary_parts) if summary_parts else "No non-shootout shots"
    cols = ["minute", "team_name", "cum_xg", "shot_xg", "player_name", "outcome_name", "is_goal"]
    ds = _build_dataset(
        "xg_race_001",
        "Cumulative xG Timeline",
        cols,
        race_rows,
        scope_note=scope_note,
        generated_sql=res.sql,
    )
    chart = ChartSpec(
        id="chart_xg_timeline",
        type="xg_timeline",
        title="Cumulative xG Race",
        subtitle=scope_note,
        data_source=ds.id,
        x_key="minute",
        y_key="cum_xg",
        category_key="team_name",
        label_key="player_name",
        reference_lines=[ReferenceLine(axis="x", value=45, label="HT")],
    )
    return ds, chart


def generate_pitch_heatmap(
    *,
    match_id: int | None = None,
    team_id: int | None = None,
    player_id: int | None = None,
    stage_filter: str = "all",
    event_type: str = "Pass",
    bins_x: int = 12,
    bins_y: int = 8,
    dsn: str | None = None,
) -> tuple[DatasetSpec, ChartSpec]:
    """Bin event locations onto a normalized 12x8 StatsBomb 120x80 pitch grid."""
    params: dict[str, Any] = {
        "bins_x": bins_x,
        "bins_y": bins_y,
        "event_type": event_type,
    }
    clauses = [
        "period < 5",
        "location_x IS NOT NULL",
        "location_y IS NOT NULL",
        "type_name = %(event_type)s",
    ]
    if match_id is not None:
        params["match_id"] = match_id
        clauses.append("match_id = %(match_id)s")
    if team_id is not None:
        params["team_id"] = team_id
        clauses.append("team_id = %(team_id)s")
    if player_id is not None:
        params["player_id"] = player_id
        clauses.append("player_id = %(player_id)s")

    where_sql = " AND ".join(clauses) + _stage_clause(stage_filter, params)
    cell_w = 120.0 / bins_x
    cell_h = 80.0 / bins_y
    sql = f"""
        WITH binned AS (
            SELECT
                LEAST(%(bins_x)s, GREATEST(1, width_bucket(location_x, 0.0, 120.0, %(bins_x)s))) AS bx,
                LEAST(%(bins_y)s, GREATEST(1, width_bucket(location_y, 0.0, 80.0, %(bins_y)s))) AS by
            FROM analytics.v_match_timeline
            WHERE {where_sql}
        )
        SELECT
            ROUND(((bx - 0.5) * {cell_w})::numeric, 2)::double precision AS bin_x,
            ROUND(((by - 0.5) * {cell_h})::numeric, 2)::double precision AS bin_y,
            COUNT(*)::integer AS event_count
        FROM binned
        GROUP BY bx, by
        ORDER BY bx, by
        LIMIT 200
    """
    res = execute_readonly_sql(sql, params=params, dsn=dsn, max_rows=200)
    total_events = sum(int(r.get("event_count") or 0) for r in res.rows)
    scope_note = f"{total_events} {event_type.lower()} events · {bins_x}×{bins_y} pitch grid"

    ds = _build_dataset(
        "pitch_heatmap_001",
        f"{event_type} Territory Heatmap",
        res.columns,
        res.rows,
        coordinate_system="statsbomb_120x80",
        scope_note=scope_note,
        generated_sql=res.sql,
    )
    chart = ChartSpec(
        id="chart_pitch_heatmap",
        type="pitch_heatmap",
        title=f"{event_type} Territory Heatmap",
        subtitle=scope_note,
        data_source=ds.id,
        x_key="bin_x",
        y_key="bin_y",
        weight_key="event_count",
        pitch_mode="full",
    )
    return ds, chart
