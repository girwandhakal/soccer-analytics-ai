"""Read-only PostgreSQL explorer queries for editions, players, teams, and matches."""

from typing import Any

import psycopg
from psycopg.rows import dict_row

from backend.sql.executor import serialize_value
from data.ingestion.db import resolve_dsn


PLAYER_SORT_COLUMNS: dict[str, str] = {
    "player_name": "player_name",
    "matches_played": "matches_played",
    "minutes_played": "minutes_played",
    "goals": "goals",
    "assists": "assists",
    "shots": "shots",
    "xg": "xg",
    "npxg": "npxg",
    "xa": "xa",
    "key_passes": "key_passes",
    "goals_minus_xg": "goals_minus_xg",
    "pass_completion_pct": "pass_completion_pct",
    "progressive_passes": "progressive_passes",
    "tackles_interceptions": "tackles_interceptions",
    "goals_per90": "goals_per90",
    "assists_per90": "assists_per90",
    "xg_per90": "xg_per90",
    "npxg_per90": "npxg_per90",
    "xa_per90": "xa_per90",
    "progressive_passes_per90": "progressive_passes_per90",
}

TEAM_SORT_COLUMNS: dict[str, str] = {
    "team_name": "team_name",
    "matches_played": "matches_played",
    "wins": "wins",
    "draws": "draws",
    "losses": "losses",
    "goals_for": "goals_for",
    "goals_against": "goals_against",
    "goal_diff": "goal_diff",
    "shots": "shots",
    "xg": "xg",
    "npxg": "npxg",
    "goals_minus_xg": "goals_minus_xg",
    "pass_completion_pct": "pass_completion_pct",
    "progressive_passes": "progressive_passes",
    "avg_possession_share": "avg_possession_share",
    "pressures": "pressures",
    "tackles_interceptions": "tackles_interceptions",
}


def _serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: serialize_value(v) for k, v in row.items()}


def _serialize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_serialize_row(r) for r in rows]


def check_db_health(dsn: str | None = None) -> dict[str, Any]:
    """Verify PostgreSQL connectivity and published edition readiness."""
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        row = conn.execute(
            """
            SELECT
                (SELECT count(*) FROM core.matches) AS matches_count,
                (SELECT count(*) FROM analytics.team_stats) AS teams_count,
                (SELECT count(*) FROM analytics.player_stats) AS players_count,
                (SELECT max(source_revision) FROM core.competition_editions) AS source_revision
            """
        ).fetchone()
    return _serialize_row(dict(row or {}))


def list_editions(dsn: str | None = None) -> list[dict[str, Any]]:
    """Return available competition editions and dataset coverage."""
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        rows = conn.execute(
            """
            SELECT
                ce.competition_id,
                ce.season_id,
                ce.competition_name,
                ce.season_name,
                ce.country_name,
                ce.source_revision,
                ce.loaded_at,
                (SELECT count(*) FROM core.matches m
                 WHERE m.competition_id = ce.competition_id AND m.season_id = ce.season_id) AS matches_count,
                (SELECT count(*) FROM analytics.team_stats ts
                 WHERE ts.competition_id = ce.competition_id AND ts.season_id = ce.season_id) AS teams_count,
                (SELECT count(*) FROM analytics.player_stats ps
                 WHERE ps.competition_id = ce.competition_id AND ps.season_id = ce.season_id) AS players_count,
                (SELECT count(*) FROM core.matches m
                 WHERE m.competition_id = ce.competition_id AND m.season_id = ce.season_id
                   AND m.match_status_360 = 'available') AS matches_with_360
            FROM core.competition_editions AS ce
            ORDER BY ce.competition_id ASC, ce.season_id ASC;
            """
        ).fetchall()
    return _serialize_rows([dict(r) for r in rows])


def list_players(
    *,
    competition_id: int = 43,
    season_id: int = 106,
    team_id: int | None = None,
    role_bucket: str | None = None,
    min_minutes: float = 0.0,
    q: str | None = None,
    sort: str = "goals",
    order: str = "desc",
    limit: int = 25,
    offset: int = 0,
    dsn: str | None = None,
) -> dict[str, Any]:
    """Return paginated, filtered player season stats from analytics.player_stats."""
    if sort not in PLAYER_SORT_COLUMNS:
        raise ValueError(f"Unsupported player sort column: {sort!r}")
    if order not in {"asc", "desc"}:
        raise ValueError(f"Unsupported sort order: {order!r}")

    where_clauses = ["competition_id = %s", "season_id = %s", "minutes_played >= %s"]
    params: list[Any] = [competition_id, season_id, min_minutes]

    if team_id is not None:
        where_clauses.append("team_id = %s")
        params.append(team_id)
    if role_bucket:
        where_clauses.append("role_bucket = %s")
        params.append(role_bucket)
    if q and q.strip():
        where_clauses.append("(player_name ILIKE %s OR team_name ILIKE %s)")
        like_q = f"%{q.strip()}%"
        params.extend([like_q, like_q])

    where_sql = " AND ".join(where_clauses)
    sort_col = PLAYER_SORT_COLUMNS[sort]
    sort_dir = "ASC" if order == "asc" else "DESC"

    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        total = conn.execute(
            f"SELECT count(*) AS total FROM analytics.player_stats WHERE {where_sql};",
            params,
        ).fetchone()["total"]

        rows = conn.execute(
            f"""
            SELECT
                competition_id, season_id, team_id, team_name, player_id, player_name,
                role_bucket, matches_played, minutes_played, goals, assists, shots,
                shots_on_target, np_goals, xg, npxg, xa, key_passes, goals_minus_xg,
                passes_completed, pass_attempts, pass_completion_pct, progressive_passes,
                pressures, tackles_interceptions, yellow_cards, red_cards,
                goals_per90, assists_per90, shots_per90, xg_per90, npxg_per90, xa_per90,
                key_passes_per90, progressive_passes_per90, pressures_per90,
                tackles_interceptions_per90, xg_per90_pct_rank, npxg_per90_pct_rank,
                xa_per90_pct_rank, progressive_passes_per90_pct_rank,
                tackles_interceptions_per90_pct_rank, metric_catalog_version
            FROM analytics.player_stats
            WHERE {where_sql}
            ORDER BY {sort_col} {sort_dir} NULLS LAST, minutes_played DESC, player_id ASC
            LIMIT %s OFFSET %s;
            """,
            [*params, limit, offset],
        ).fetchall()

    return {
        "items": _serialize_rows([dict(r) for r in rows]),
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }


def get_player_detail(
    player_id: int,
    *,
    competition_id: int = 43,
    season_id: int = 106,
    dsn: str | None = None,
) -> dict[str, Any] | None:
    """Return player profile, tournament totals/percentiles, and per-match splits."""
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        player = conn.execute(
            """
            SELECT player_id, player_name, player_nickname, country_name
            FROM core.players
            WHERE player_id = %s;
            """,
            (player_id,),
        ).fetchone()
        if player is None:
            return None

        season_rows = conn.execute(
            """
            SELECT *
            FROM analytics.player_stats
            WHERE player_id = %s AND competition_id = %s AND season_id = %s
            ORDER BY minutes_played DESC;
            """,
            (player_id, competition_id, season_id),
        ).fetchall()

        match_rows = conn.execute(
            """
            SELECT
                pms.*,
                m.home_team_id,
                m.away_team_id,
                m.home_score,
                m.away_score,
                ht.team_name AS home_team_name,
                at.team_name AS away_team_name
            FROM analytics.player_match_stats AS pms
            JOIN core.matches AS m ON m.match_id = pms.match_id
            JOIN core.teams AS ht ON ht.team_id = m.home_team_id
            JOIN core.teams AS at ON at.team_id = m.away_team_id
            WHERE pms.player_id = %s
              AND pms.competition_id = %s
              AND pms.season_id = %s
            ORDER BY pms.match_date ASC, pms.match_id ASC;
            """,
            (player_id, competition_id, season_id),
        ).fetchall()

    return {
        "player": _serialize_row(dict(player)),
        "season_stats": _serialize_rows([dict(r) for r in season_rows]),
        "matches": _serialize_rows([dict(r) for r in match_rows]),
    }


def list_teams(
    *,
    competition_id: int = 43,
    season_id: int = 106,
    q: str | None = None,
    sort: str = "goals_for",
    order: str = "desc",
    limit: int = 32,
    offset: int = 0,
    dsn: str | None = None,
) -> dict[str, Any]:
    """Return paginated team tournament stats from analytics.team_stats."""
    if sort not in TEAM_SORT_COLUMNS:
        raise ValueError(f"Unsupported team sort column: {sort!r}")
    if order not in {"asc", "desc"}:
        raise ValueError(f"Unsupported sort order: {order!r}")

    where_clauses = ["competition_id = %s", "season_id = %s"]
    params: list[Any] = [competition_id, season_id]
    if q and q.strip():
        where_clauses.append("team_name ILIKE %s")
        params.append(f"%{q.strip()}%")

    where_sql = " AND ".join(where_clauses)
    sort_col = TEAM_SORT_COLUMNS[sort]
    sort_dir = "ASC" if order == "asc" else "DESC"

    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        total = conn.execute(
            f"SELECT count(*) AS total FROM analytics.team_stats WHERE {where_sql};",
            params,
        ).fetchone()["total"]

        rows = conn.execute(
            f"""
            SELECT *
            FROM analytics.team_stats
            WHERE {where_sql}
            ORDER BY {sort_col} {sort_dir} NULLS LAST, team_id ASC
            LIMIT %s OFFSET %s;
            """,
            [*params, limit, offset],
        ).fetchall()

    return {
        "items": _serialize_rows([dict(r) for r in rows]),
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }


def get_team_detail(
    team_id: int,
    *,
    competition_id: int = 43,
    season_id: int = 106,
    dsn: str | None = None,
) -> dict[str, Any] | None:
    """Return team tournament stats, match splits, and squad roster."""
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        team_row = conn.execute(
            """
            SELECT ts.*, t.country_name
            FROM analytics.team_stats AS ts
            JOIN core.teams AS t ON t.team_id = ts.team_id
            WHERE ts.team_id = %s AND ts.competition_id = %s AND ts.season_id = %s;
            """,
            (team_id, competition_id, season_id),
        ).fetchone()
        if team_row is None:
            return None

        matches = conn.execute(
            """
            SELECT
                tms.*,
                m.home_score,
                m.away_score,
                m.stadium_name,
                m.kick_off
            FROM analytics.team_match_stats AS tms
            JOIN core.matches AS m ON m.match_id = tms.match_id
            WHERE tms.team_id = %s AND tms.competition_id = %s AND tms.season_id = %s
            ORDER BY tms.match_date ASC, tms.match_id ASC;
            """,
            (team_id, competition_id, season_id),
        ).fetchall()

        squad = conn.execute(
            """
            SELECT
                player_id, player_name, role_bucket, matches_played, minutes_played,
                goals, assists, shots, xg, npxg, xa, key_passes, progressive_passes,
                pass_completion_pct, tackles_interceptions, yellow_cards, red_cards
            FROM analytics.player_stats
            WHERE team_id = %s AND competition_id = %s AND season_id = %s
            ORDER BY minutes_played DESC, goals DESC, player_name ASC;
            """,
            (team_id, competition_id, season_id),
        ).fetchall()

    return {
        "team": _serialize_row(dict(team_row)),
        "matches": _serialize_rows([dict(r) for r in matches]),
        "squad": _serialize_rows([dict(r) for r in squad]),
    }


def list_matches(
    *,
    competition_id: int = 43,
    season_id: int = 106,
    stage_name: str | None = None,
    team_id: int | None = None,
    limit: int = 64,
    offset: int = 0,
    dsn: str | None = None,
) -> dict[str, Any]:
    """Return ordered, paginated tournament matches with team names and xG."""
    where_clauses = ["m.competition_id = %s", "m.season_id = %s"]
    params: list[Any] = [competition_id, season_id]

    if stage_name:
        where_clauses.append("m.stage_name = %s")
        params.append(stage_name)
    if team_id is not None:
        where_clauses.append("(m.home_team_id = %s OR m.away_team_id = %s)")
        params.extend([team_id, team_id])

    where_sql = " AND ".join(where_clauses)

    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        total = conn.execute(
            f"SELECT count(*) AS total FROM core.matches AS m WHERE {where_sql};",
            params,
        ).fetchone()["total"]

        rows = conn.execute(
            f"""
            SELECT
                m.match_id,
                m.competition_id,
                m.season_id,
                m.stage_name,
                m.match_week,
                m.match_date,
                m.kick_off,
                m.home_team_id,
                ht.team_name AS home_team_name,
                m.away_team_id,
                at.team_name AS away_team_name,
                m.home_score,
                m.away_score,
                m.stadium_name,
                m.referee_name,
                htms.xg AS home_xg,
                atms.xg AS away_xg
            FROM core.matches AS m
            JOIN core.teams AS ht ON ht.team_id = m.home_team_id
            JOIN core.teams AS at ON at.team_id = m.away_team_id
            LEFT JOIN analytics.team_match_stats AS htms
                ON htms.match_id = m.match_id AND htms.team_id = m.home_team_id
            LEFT JOIN analytics.team_match_stats AS atms
                ON atms.match_id = m.match_id AND atms.team_id = m.away_team_id
            WHERE {where_sql}
            ORDER BY m.match_date ASC, m.kick_off ASC NULLS LAST, m.match_id ASC
            LIMIT %s OFFSET %s;
            """,
            [*params, limit, offset],
        ).fetchall()

    return {
        "items": _serialize_rows([dict(r) for r in rows]),
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }


def get_match_detail(match_id: int, *, dsn: str | None = None) -> dict[str, Any] | None:
    """Return match metadata, team match stats, lineups, and shot summary."""
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        match_row = conn.execute(
            """
            SELECT
                m.match_id, m.competition_id, m.season_id, m.stage_name, m.match_week,
                m.match_date, m.kick_off, m.home_team_id, ht.team_name AS home_team_name,
                m.away_team_id, at.team_name AS away_team_name, m.home_score, m.away_score,
                m.stadium_name, m.stadium_country, m.referee_name, m.match_status_360
            FROM core.matches AS m
            JOIN core.teams AS ht ON ht.team_id = m.home_team_id
            JOIN core.teams AS at ON at.team_id = m.away_team_id
            WHERE m.match_id = %s;
            """,
            (match_id,),
        ).fetchone()
        if match_row is None:
            return None

        team_stats = conn.execute(
            """
            SELECT tms.*, mt.managers
            FROM analytics.team_match_stats AS tms
            JOIN core.match_teams AS mt
                ON mt.match_id = tms.match_id AND mt.team_id = tms.team_id
            WHERE tms.match_id = %s
            ORDER BY CASE WHEN tms.side = 'home' THEN 0 ELSE 1 END;
            """,
            (match_id,),
        ).fetchall()

        lineups = conn.execute(
            """
            SELECT
                l.team_id,
                t.team_name,
                l.player_id,
                p.player_name,
                l.jersey_number,
                l.cards,
                pms.role_bucket,
                COALESCE(pms.minutes_played, 0) AS minutes_played,
                COALESCE(pms.goals, 0) AS goals,
                COALESCE(pms.assists, 0) AS assists,
                COALESCE(pms.shots, 0) AS shots,
                COALESCE(pms.xg, 0) AS xg,
                COALESCE(pms.key_passes, 0) AS key_passes,
                COALESCE(pms.progressive_passes, 0) AS progressive_passes
            FROM core.lineups AS l
            JOIN core.teams AS t ON t.team_id = l.team_id
            JOIN core.players AS p ON p.player_id = l.player_id
            LEFT JOIN analytics.player_match_stats AS pms
                ON pms.match_id = l.match_id
               AND pms.team_id = l.team_id
               AND pms.player_id = l.player_id
            WHERE l.match_id = %s
            ORDER BY l.team_id ASC, COALESCE(pms.minutes_played, 0) DESC, l.jersey_number ASC;
            """,
            (match_id,),
        ).fetchall()

        shots = conn.execute(
            """
            SELECT
                event_id, team_id, team_name, player_id, player_name, period,
                minute, second, location_x, location_y, statsbomb_xg,
                outcome_name, shot_type_name, body_part_name, is_goal, is_penalty
            FROM analytics.v_shots
            WHERE match_id = %s
            ORDER BY period ASC, minute ASC, second ASC, event_id ASC;
            """,
            (match_id,),
        ).fetchall()

    return {
        "match": _serialize_row(dict(match_row)),
        "team_stats": _serialize_rows([dict(r) for r in team_stats]),
        "lineups": _serialize_rows([dict(r) for r in lineups]),
        "shots": _serialize_rows([dict(r) for r in shots]),
    }


def list_match_events(
    match_id: int,
    *,
    period: int | None = None,
    team_id: int | None = None,
    type_name: str | None = None,
    limit: int = 100,
    offset: int = 0,
    dsn: str | None = None,
) -> dict[str, Any] | None:
    """Return ordered, paginated events from analytics.v_match_timeline."""
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        exists = conn.execute(
            "SELECT 1 FROM core.matches WHERE match_id = %s;",
            (match_id,),
        ).fetchone()
        if exists is None:
            return None

        where_clauses = ["match_id = %s"]
        params: list[Any] = [match_id]
        if period is not None:
            where_clauses.append("period = %s")
            params.append(period)
        if team_id is not None:
            where_clauses.append("team_id = %s")
            params.append(team_id)
        if type_name and type_name.strip():
            where_clauses.append("type_name = %s")
            params.append(type_name.strip())

        where_sql = " AND ".join(where_clauses)
        total = conn.execute(
            f"SELECT count(*) AS total FROM analytics.v_match_timeline WHERE {where_sql};",
            params,
        ).fetchone()["total"]

        rows = conn.execute(
            f"""
            SELECT
                event_id, match_id, event_index, stage_name, period,
                event_timestamp, minute, second, type_id, type_name,
                team_id, team_name, player_id, player_name, position_name,
                location_x, location_y, possession, card_type, tactics_formation
            FROM analytics.v_match_timeline
            WHERE {where_sql}
            ORDER BY event_index ASC
            LIMIT %s OFFSET %s;
            """,
            [*params, limit, offset],
        ).fetchall()

    return {
        "items": _serialize_rows([dict(r) for r in rows]),
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }
