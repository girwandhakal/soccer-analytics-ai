"""Build Gold analytics tables from core PostgreSQL tables and metric catalog."""

from dataclasses import dataclass
import json
import math
from pathlib import Path
import sys
from typing import Any

import psycopg

from data.ingestion.db import PROJECT_ROOT, resolve_dsn
from data.ingestion.migrate import DEFAULT_MIGRATIONS_DIR, apply_migrations


DEFAULT_CATALOG_PATH = PROJECT_ROOT / "data" / "metrics" / "catalog.json"
EXCLUDED_PROGRESSIVE_PASS_TYPES = frozenset(
    {"Free Kick", "Corner", "Throw-in", "Goal Kick", "Kick Off"}
)


@dataclass(frozen=True)
class AnalyticsBuildSummary:
    metric_catalog_version: str
    source_revision: str
    player_match_stats_rows: int
    team_match_stats_rows: int
    player_stats_rows: int
    team_stats_rows: int


def load_metric_catalog(catalog_path: Path = DEFAULT_CATALOG_PATH) -> dict[str, Any]:
    """Load the versioned metric catalog JSON."""
    return json.loads(catalog_path.read_text(encoding="utf-8"))


def classify_role_bucket(
    position_name: str | None,
    role_buckets: dict[str, list[str]] | None = None,
) -> str | None:
    """Map a StatsBomb position_name to GK, DF, MF, or FW."""
    if not position_name:
        return None
    buckets = role_buckets or load_metric_catalog()["role_buckets"]
    for bucket, positions in buckets.items():
        if position_name in positions:
            return bucket
    return None


def is_progressive_pass(
    start_x: float | None,
    start_y: float | None,
    end_x: float,
    end_y: float,
    outcome_name: str | None,
    pass_type_name: str | None,
) -> bool:
    """Evaluate the catalog progressive-pass rule on [0, 120] x [0, 80] coordinates."""
    if outcome_name is not None or start_x is None or start_y is None:
        return False
    if pass_type_name in EXCLUDED_PROGRESSIVE_PASS_TYPES:
        return False
    start_dist = math.hypot(120.0 - start_x, 40.0 - start_y)
    end_dist = math.hypot(120.0 - end_x, 40.0 - end_y)
    return end_dist <= 0.75 * start_dist or (start_x >= 60.0 and (end_x - start_x) >= 10.0)


def compute_per90(value: float, minutes_played: float) -> float | None:
    """Compute per-90 rate, returning None when minutes_played is zero."""
    if minutes_played <= 0.0:
        return None
    return 90.0 * value / minutes_played


def _role_bucket_case_sql(role_buckets: dict[str, list[str]]) -> str:
    clauses = []
    for bucket, positions in role_buckets.items():
        quoted = ", ".join("'" + pos.replace("'", "''") + "'" for pos in positions)
        clauses.append(f"WHEN position_name IN ({quoted}) THEN '{bucket}'")
    return "CASE " + " ".join(clauses) + " ELSE NULL END"


def _populate_analytics(
    conn: psycopg.Connection,
    catalog_version: str,
    source_revision: str,
    role_buckets: dict[str, list[str]],
) -> tuple[int, int, int, int]:
    role_case_sql = _role_bucket_case_sql(role_buckets)

    with conn.cursor() as cur:
        cur.execute(
            """
            TRUNCATE
                analytics.player_match_stats,
                analytics.team_match_stats,
                analytics.player_stats,
                analytics.team_stats
            CASCADE;
            """
        )

        cur.execute(
            f"""
            WITH player_roles AS (
                SELECT DISTINCT ON (m.competition_id, m.season_id, e.team_id, e.player_id)
                    m.competition_id,
                    m.season_id,
                    e.team_id,
                    e.player_id,
                    ({role_case_sql}) AS role_bucket
                FROM core.events AS e
                JOIN core.matches AS m ON m.match_id = e.match_id
                WHERE e.period < 5
                  AND e.player_id IS NOT NULL
                  AND e.position_name IS NOT NULL
                GROUP BY m.competition_id, m.season_id, e.team_id, e.player_id, e.position_name
                ORDER BY m.competition_id, m.season_id, e.team_id, e.player_id, count(*) DESC, e.position_name ASC
            ),
            appearances AS (
                SELECT
                    match_id,
                    team_id,
                    player_id,
                    SUM(minutes_played) AS minutes_played
                FROM core.player_intervals
                GROUP BY match_id, team_id, player_id
                UNION
                SELECT DISTINCT
                    e.match_id,
                    e.team_id,
                    e.player_id,
                    0.0 AS minutes_played
                FROM core.events AS e
                WHERE e.period < 5
                  AND e.player_id IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1
                      FROM core.player_intervals AS pi
                      WHERE pi.match_id = e.match_id
                        AND pi.team_id = e.team_id
                        AND pi.player_id = e.player_id
                  )
            ),
            shot_agg AS (
                SELECT
                    match_id,
                    team_id,
                    player_id,
                    COUNT(*) AS shots,
                    COUNT(*) FILTER (WHERE outcome_name IN ('Goal', 'Saved', 'Saved To Post')) AS shots_on_target,
                    COUNT(*) FILTER (WHERE is_goal) AS goals,
                    COUNT(*) FILTER (WHERE is_goal AND NOT is_penalty) AS np_goals,
                    COALESCE(SUM(statsbomb_xg), 0.0) AS xg,
                    COALESCE(SUM(statsbomb_xg) FILTER (WHERE NOT is_penalty), 0.0) AS npxg
                FROM analytics.v_shots
                WHERE period < 5
                GROUP BY match_id, team_id, player_id
            ),
            pass_agg AS (
                SELECT
                    p.match_id,
                    p.team_id,
                    p.player_id,
                    COUNT(*) AS total_pass_events,
                    COUNT(*) FILTER (WHERE p.is_completed) AS passes_completed,
                    COUNT(*) FILTER (
                        WHERE p.is_completed OR p.outcome_name IN ('Incomplete', 'Out', 'Pass Offside')
                    ) AS pass_attempts,
                    COUNT(*) FILTER (WHERE p.is_progressive) AS progressive_passes,
                    COUNT(*) FILTER (WHERE p.goal_assist) AS assists,
                    COUNT(*) FILTER (WHERE p.shot_assist OR p.goal_assist) AS key_passes,
                    COUNT(*) FILTER (WHERE p.is_cross) AS crosses,
                    COUNT(*) FILTER (WHERE p.through_ball) AS through_balls,
                    COALESCE(SUM(s.statsbomb_xg), 0.0) AS xa
                FROM analytics.v_passes AS p
                LEFT JOIN core.shots AS s
                    ON s.event_id = p.assisted_shot_id
                   AND s.period < 5
                WHERE p.period < 5
                GROUP BY p.match_id, p.team_id, p.player_id
            ),
            event_agg AS (
                SELECT
                    match_id,
                    team_id,
                    player_id,
                    COUNT(*) FILTER (WHERE type_id = 17) AS pressures,
                    COUNT(*) FILTER (
                        WHERE (type_id = 4 AND payload->'duel'->'type'->>'name' = 'Tackle')
                           OR type_id = 10
                    ) AS tackles_interceptions,
                    COUNT(*) FILTER (WHERE type_id = 9) AS clearances,
                    COUNT(*) FILTER (WHERE type_id = 6) AS blocks,
                    COUNT(*) FILTER (WHERE type_id = 2) AS ball_recoveries,
                    COUNT(*) FILTER (WHERE card_type IN ('Yellow Card', 'Second Yellow')) AS yellow_cards,
                    COUNT(*) FILTER (WHERE card_type IN ('Red Card', 'Second Yellow')) AS red_cards
                FROM core.events
                WHERE period < 5
                  AND player_id IS NOT NULL
                GROUP BY match_id, team_id, player_id
            )
            INSERT INTO analytics.player_match_stats (
                match_id, competition_id, season_id, team_id, team_name, player_id, player_name,
                stage_name, match_date, role_bucket, minutes_played,
                goals, assists, shots, shots_on_target, np_goals, xg, npxg, xa, key_passes, goals_minus_xg,
                total_pass_events, passes_completed, pass_attempts, pass_completion_pct,
                progressive_passes, crosses, through_balls,
                pressures, tackles_interceptions, clearances, blocks, ball_recoveries,
                yellow_cards, red_cards
            )
            SELECT
                a.match_id,
                m.competition_id,
                m.season_id,
                a.team_id,
                t.team_name,
                a.player_id,
                pl.player_name,
                m.stage_name,
                m.match_date,
                pr.role_bucket,
                a.minutes_played,
                COALESCE(sa.goals, 0),
                COALESCE(pa.assists, 0),
                COALESCE(sa.shots, 0),
                COALESCE(sa.shots_on_target, 0),
                COALESCE(sa.np_goals, 0),
                COALESCE(sa.xg, 0.0),
                COALESCE(sa.npxg, 0.0),
                COALESCE(pa.xa, 0.0),
                COALESCE(pa.key_passes, 0),
                COALESCE(sa.goals, 0) - COALESCE(sa.xg, 0.0),
                COALESCE(pa.total_pass_events, 0),
                COALESCE(pa.passes_completed, 0),
                COALESCE(pa.pass_attempts, 0),
                100.0 * COALESCE(pa.passes_completed, 0) / NULLIF(COALESCE(pa.pass_attempts, 0), 0),
                COALESCE(pa.progressive_passes, 0),
                COALESCE(pa.crosses, 0),
                COALESCE(pa.through_balls, 0),
                COALESCE(ea.pressures, 0),
                COALESCE(ea.tackles_interceptions, 0),
                COALESCE(ea.clearances, 0),
                COALESCE(ea.blocks, 0),
                COALESCE(ea.ball_recoveries, 0),
                COALESCE(ea.yellow_cards, 0),
                COALESCE(ea.red_cards, 0)
            FROM appearances AS a
            JOIN core.matches AS m ON m.match_id = a.match_id
            JOIN core.teams AS t ON t.team_id = a.team_id
            JOIN core.players AS pl ON pl.player_id = a.player_id
            LEFT JOIN player_roles AS pr
                ON pr.competition_id = m.competition_id
               AND pr.season_id = m.season_id
               AND pr.team_id = a.team_id
               AND pr.player_id = a.player_id
            LEFT JOIN shot_agg AS sa
                ON sa.match_id = a.match_id AND sa.team_id = a.team_id AND sa.player_id = a.player_id
            LEFT JOIN pass_agg AS pa
                ON pa.match_id = a.match_id AND pa.team_id = a.team_id AND pa.player_id = a.player_id
            LEFT JOIN event_agg AS ea
                ON ea.match_id = a.match_id AND ea.team_id = a.team_id AND ea.player_id = a.player_id;
            """
        )
        pms_rows = cur.rowcount

        cur.execute(
            """
            WITH shot_agg AS (
                SELECT
                    match_id,
                    team_id,
                    COUNT(*) AS shots,
                    COUNT(*) FILTER (WHERE outcome_name IN ('Goal', 'Saved', 'Saved To Post')) AS shots_on_target,
                    COUNT(*) FILTER (WHERE is_goal) AS shot_goals,
                    COALESCE(SUM(statsbomb_xg), 0.0) AS xg,
                    COALESCE(SUM(statsbomb_xg) FILTER (WHERE NOT is_penalty), 0.0) AS npxg
                FROM analytics.v_shots
                WHERE period < 5
                GROUP BY match_id, team_id
            ),
            pass_agg AS (
                SELECT
                    p.match_id,
                    p.team_id,
                    COUNT(*) AS total_pass_events,
                    COUNT(*) FILTER (WHERE p.is_completed) AS passes_completed,
                    COUNT(*) FILTER (
                        WHERE p.is_completed OR p.outcome_name IN ('Incomplete', 'Out', 'Pass Offside')
                    ) AS pass_attempts,
                    COUNT(*) FILTER (WHERE p.is_progressive) AS progressive_passes,
                    COUNT(*) FILTER (WHERE p.shot_assist OR p.goal_assist) AS key_passes,
                    COALESCE(SUM(s.statsbomb_xg), 0.0) AS xa
                FROM analytics.v_passes AS p
                LEFT JOIN core.shots AS s
                    ON s.event_id = p.assisted_shot_id
                   AND s.period < 5
                WHERE p.period < 5
                GROUP BY p.match_id, p.team_id
            ),
            match_event_totals AS (
                SELECT match_id, COUNT(*) AS total_events
                FROM core.events
                WHERE period < 5
                GROUP BY match_id
            ),
            possession_agg AS (
                SELECT match_id, possession_team_id AS team_id, COUNT(*) AS poss_events
                FROM core.events
                WHERE period < 5
                GROUP BY match_id, possession_team_id
            ),
            team_event_agg AS (
                SELECT
                    match_id,
                    team_id,
                    COUNT(*) FILTER (WHERE type_id = 25) AS own_goals_for,
                    COUNT(*) FILTER (WHERE type_id = 17) AS pressures,
                    COUNT(*) FILTER (
                        WHERE (type_id = 4 AND payload->'duel'->'type'->>'name' = 'Tackle')
                           OR type_id = 10
                    ) AS tackles_interceptions,
                    COUNT(*) FILTER (WHERE type_id = 9) AS clearances,
                    COUNT(*) FILTER (WHERE card_type IN ('Yellow Card', 'Second Yellow')) AS yellow_cards,
                    COUNT(*) FILTER (WHERE card_type IN ('Red Card', 'Second Yellow')) AS red_cards
                FROM core.events
                WHERE period < 5
                GROUP BY match_id, team_id
            )
            INSERT INTO analytics.team_match_stats (
                match_id, competition_id, season_id, team_id, team_name,
                opponent_team_id, opponent_team_name, side, stage_name, match_date,
                goals_for, shot_goals, own_goals_for, goals_against,
                shots, shots_on_target, xg, npxg, goals_minus_xg,
                total_pass_events, passes_completed, pass_attempts, pass_completion_pct,
                progressive_passes, key_passes, xa, possession_events_share,
                pressures, tackles_interceptions, clearances, yellow_cards, red_cards
            )
            SELECT
                mt.match_id,
                m.competition_id,
                m.season_id,
                mt.team_id,
                t.team_name,
                opp.team_id,
                opp_t.team_name,
                mt.side,
                m.stage_name,
                m.match_date,
                mt.goals_for,
                COALESCE(sa.shot_goals, 0),
                COALESCE(tea.own_goals_for, 0),
                mt.goals_against,
                COALESCE(sa.shots, 0),
                COALESCE(sa.shots_on_target, 0),
                COALESCE(sa.xg, 0.0),
                COALESCE(sa.npxg, 0.0),
                COALESCE(sa.shot_goals, 0) - COALESCE(sa.xg, 0.0),
                COALESCE(pa.total_pass_events, 0),
                COALESCE(pa.passes_completed, 0),
                COALESCE(pa.pass_attempts, 0),
                100.0 * COALESCE(pa.passes_completed, 0) / NULLIF(COALESCE(pa.pass_attempts, 0), 0),
                COALESCE(pa.progressive_passes, 0),
                COALESCE(pa.key_passes, 0),
                COALESCE(pa.xa, 0.0),
                100.0 * COALESCE(po.poss_events, 0) / NULLIF(met.total_events, 0),
                COALESCE(tea.pressures, 0),
                COALESCE(tea.tackles_interceptions, 0),
                COALESCE(tea.clearances, 0),
                COALESCE(tea.yellow_cards, 0),
                COALESCE(tea.red_cards, 0)
            FROM core.match_teams AS mt
            JOIN core.matches AS m ON m.match_id = mt.match_id
            JOIN core.teams AS t ON t.team_id = mt.team_id
            JOIN core.match_teams AS opp ON opp.match_id = mt.match_id AND opp.team_id <> mt.team_id
            JOIN core.teams AS opp_t ON opp_t.team_id = opp.team_id
            LEFT JOIN shot_agg AS sa ON sa.match_id = mt.match_id AND sa.team_id = mt.team_id
            LEFT JOIN pass_agg AS pa ON pa.match_id = mt.match_id AND pa.team_id = mt.team_id
            LEFT JOIN match_event_totals AS met ON met.match_id = mt.match_id
            LEFT JOIN possession_agg AS po ON po.match_id = mt.match_id AND po.team_id = mt.team_id
            LEFT JOIN team_event_agg AS tea ON tea.match_id = mt.match_id AND tea.team_id = mt.team_id;
            """
        )
        tms_rows = cur.rowcount

        cur.execute(
            """
            WITH base AS (
                SELECT
                    competition_id,
                    season_id,
                    team_id,
                    team_name,
                    player_id,
                    player_name,
                    MAX(role_bucket) AS role_bucket,
                    COUNT(*) FILTER (WHERE minutes_played > 0) AS matches_played,
                    SUM(minutes_played) AS minutes_played,
                    SUM(goals) AS goals,
                    SUM(assists) AS assists,
                    SUM(shots) AS shots,
                    SUM(shots_on_target) AS shots_on_target,
                    SUM(np_goals) AS np_goals,
                    SUM(xg) AS xg,
                    SUM(npxg) AS npxg,
                    SUM(xa) AS xa,
                    SUM(key_passes) AS key_passes,
                    SUM(goals) - SUM(xg) AS goals_minus_xg,
                    SUM(passes_completed) AS passes_completed,
                    SUM(pass_attempts) AS pass_attempts,
                    100.0 * SUM(passes_completed) / NULLIF(SUM(pass_attempts), 0) AS pass_completion_pct,
                    SUM(progressive_passes) AS progressive_passes,
                    SUM(pressures) AS pressures,
                    SUM(tackles_interceptions) AS tackles_interceptions,
                    SUM(yellow_cards) AS yellow_cards,
                    SUM(red_cards) AS red_cards,
                    90.0 * SUM(goals) / NULLIF(SUM(minutes_played), 0) AS goals_per90,
                    90.0 * SUM(assists) / NULLIF(SUM(minutes_played), 0) AS assists_per90,
                    90.0 * SUM(shots) / NULLIF(SUM(minutes_played), 0) AS shots_per90,
                    90.0 * SUM(xg) / NULLIF(SUM(minutes_played), 0) AS xg_per90,
                    90.0 * SUM(npxg) / NULLIF(SUM(minutes_played), 0) AS npxg_per90,
                    90.0 * SUM(xa) / NULLIF(SUM(minutes_played), 0) AS xa_per90,
                    90.0 * SUM(key_passes) / NULLIF(SUM(minutes_played), 0) AS key_passes_per90,
                    90.0 * SUM(progressive_passes) / NULLIF(SUM(minutes_played), 0) AS progressive_passes_per90,
                    90.0 * SUM(pressures) / NULLIF(SUM(minutes_played), 0) AS pressures_per90,
                    90.0 * SUM(tackles_interceptions) / NULLIF(SUM(minutes_played), 0) AS tackles_interceptions_per90
                FROM analytics.player_match_stats
                GROUP BY competition_id, season_id, team_id, team_name, player_id, player_name
            ),
            pcts AS (
                SELECT
                    competition_id,
                    season_id,
                    team_id,
                    player_id,
                    PERCENT_RANK() OVER (PARTITION BY competition_id, season_id, role_bucket ORDER BY xg_per90) AS xg_per90_pct_rank,
                    PERCENT_RANK() OVER (PARTITION BY competition_id, season_id, role_bucket ORDER BY npxg_per90) AS npxg_per90_pct_rank,
                    PERCENT_RANK() OVER (PARTITION BY competition_id, season_id, role_bucket ORDER BY xa_per90) AS xa_per90_pct_rank,
                    PERCENT_RANK() OVER (PARTITION BY competition_id, season_id, role_bucket ORDER BY progressive_passes_per90) AS progressive_passes_per90_pct_rank,
                    PERCENT_RANK() OVER (PARTITION BY competition_id, season_id, role_bucket ORDER BY tackles_interceptions_per90) AS tackles_interceptions_per90_pct_rank
                FROM base
                WHERE minutes_played > 0 AND role_bucket IS NOT NULL
            )
            INSERT INTO analytics.player_stats (
                competition_id, season_id, team_id, team_name, player_id, player_name,
                role_bucket, matches_played, minutes_played,
                goals, assists, shots, shots_on_target, np_goals, xg, npxg, xa, key_passes,
                goals_minus_xg, passes_completed, pass_attempts, pass_completion_pct,
                progressive_passes, pressures, tackles_interceptions, yellow_cards, red_cards,
                goals_per90, assists_per90, shots_per90, xg_per90, npxg_per90, xa_per90,
                key_passes_per90, progressive_passes_per90, pressures_per90, tackles_interceptions_per90,
                xg_per90_pct_rank, npxg_per90_pct_rank, xa_per90_pct_rank,
                progressive_passes_per90_pct_rank, tackles_interceptions_per90_pct_rank,
                metric_catalog_version, source_revision
            )
            SELECT
                b.competition_id, b.season_id, b.team_id, b.team_name, b.player_id, b.player_name,
                b.role_bucket, b.matches_played, b.minutes_played,
                b.goals, b.assists, b.shots, b.shots_on_target, b.np_goals, b.xg, b.npxg, b.xa, b.key_passes,
                b.goals_minus_xg, b.passes_completed, b.pass_attempts, b.pass_completion_pct,
                b.progressive_passes, b.pressures, b.tackles_interceptions, b.yellow_cards, b.red_cards,
                b.goals_per90, b.assists_per90, b.shots_per90, b.xg_per90, b.npxg_per90, b.xa_per90,
                b.key_passes_per90, b.progressive_passes_per90, b.pressures_per90, b.tackles_interceptions_per90,
                p.xg_per90_pct_rank, p.npxg_per90_pct_rank, p.xa_per90_pct_rank,
                p.progressive_passes_per90_pct_rank, p.tackles_interceptions_per90_pct_rank,
                %s, %s
            FROM base AS b
            LEFT JOIN pcts AS p
                ON p.competition_id = b.competition_id
               AND p.season_id = b.season_id
               AND p.team_id = b.team_id
               AND p.player_id = b.player_id;
            """,
            (catalog_version, source_revision),
        )
        ps_rows = cur.rowcount

        cur.execute(
            """
            INSERT INTO analytics.team_stats (
                competition_id, season_id, team_id, team_name,
                matches_played, wins, draws, losses,
                goals_for, shot_goals, own_goals_for, goals_against, goal_diff,
                shots, shots_on_target, xg, npxg, goals_minus_xg,
                passes_completed, pass_attempts, pass_completion_pct, progressive_passes,
                avg_possession_share, pressures, tackles_interceptions, yellow_cards, red_cards,
                metric_catalog_version, source_revision
            )
            SELECT
                competition_id,
                season_id,
                team_id,
                team_name,
                COUNT(*),
                COUNT(*) FILTER (WHERE goals_for > goals_against),
                COUNT(*) FILTER (WHERE goals_for = goals_against),
                COUNT(*) FILTER (WHERE goals_for < goals_against),
                SUM(goals_for),
                SUM(shot_goals),
                SUM(own_goals_for),
                SUM(goals_against),
                SUM(goals_for) - SUM(goals_against),
                SUM(shots),
                SUM(shots_on_target),
                SUM(xg),
                SUM(npxg),
                SUM(shot_goals) - SUM(xg),
                SUM(passes_completed),
                SUM(pass_attempts),
                100.0 * SUM(passes_completed) / NULLIF(SUM(pass_attempts), 0),
                SUM(progressive_passes),
                AVG(possession_events_share),
                SUM(pressures),
                SUM(tackles_interceptions),
                SUM(yellow_cards),
                SUM(red_cards),
                %s,
                %s
            FROM analytics.team_match_stats
            GROUP BY competition_id, season_id, team_id, team_name;
            """,
            (catalog_version, source_revision),
        )
        ts_rows = cur.rowcount

    return pms_rows, tms_rows, ps_rows, ts_rows


def _validate_analytics_reconciliation(conn: psycopg.Connection) -> None:
    checks = conn.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM core.matches) AS core_matches,
            (SELECT COUNT(*) FROM analytics.team_match_stats) AS tms_rows,
            (SELECT COALESCE(SUM(home_score + away_score), 0) FROM core.matches) AS core_goals,
            (SELECT COALESCE(SUM(goals_for), 0) FROM analytics.team_match_stats) AS tms_goals,
            (SELECT COUNT(*) FROM core.shots WHERE period < 5) AS core_shots,
            (SELECT COALESCE(SUM(shots), 0) FROM analytics.team_match_stats) AS tms_shots,
            (SELECT COUNT(*) FROM core.passes WHERE period < 5 AND outcome_name IS NULL) AS core_comp_passes,
            (SELECT COALESCE(SUM(passes_completed), 0) FROM analytics.team_match_stats) AS tms_comp_passes,
            (SELECT COUNT(*) FROM core.passes WHERE period < 5 AND (outcome_name IS NULL OR outcome_name IN ('Incomplete', 'Out', 'Pass Offside'))) AS core_att_passes,
            (SELECT COALESCE(SUM(pass_attempts), 0) FROM analytics.team_match_stats) AS tms_att_passes
        ;
        """
    ).fetchone()
    if checks is None:
        raise ValueError("Analytics reconciliation query returned no row.")
    (
        core_matches,
        tms_rows,
        core_goals,
        tms_goals,
        core_shots,
        tms_shots,
        core_comp_passes,
        tms_comp_passes,
        core_att_passes,
        tms_att_passes,
    ) = checks

    if tms_rows != 2 * core_matches:
        raise ValueError(f"Expected {2 * core_matches} team_match_stats rows, found {tms_rows}.")
    if tms_goals != core_goals:
        raise ValueError(f"Goals mismatch: core={core_goals}, analytics={tms_goals}.")
    if tms_shots != core_shots:
        raise ValueError(f"Shots mismatch: core={core_shots}, analytics={tms_shots}.")
    if tms_comp_passes != core_comp_passes:
        raise ValueError(f"Completed passes mismatch: core={core_comp_passes}, analytics={tms_comp_passes}.")
    if tms_att_passes != core_att_passes:
        raise ValueError(f"Pass attempts mismatch: core={core_att_passes}, analytics={tms_att_passes}.")


def build_analytics(
    dsn: str,
    catalog_path: Path = DEFAULT_CATALOG_PATH,
    apply_schema: bool = True,
) -> AnalyticsBuildSummary:
    """Build analytics.* tables from core.* atomically with reconciliation checks."""
    if apply_schema:
        apply_migrations(dsn, DEFAULT_MIGRATIONS_DIR)

    catalog = load_metric_catalog(catalog_path)
    catalog_version = str(catalog["version"])
    role_buckets: dict[str, list[str]] = catalog["role_buckets"]

    with psycopg.connect(dsn) as conn:
        row = conn.execute(
            "SELECT source_revision FROM core.competition_editions LIMIT 1;"
        ).fetchone()
        if row is None:
            raise ValueError("core.competition_editions is empty; run data.ingestion.load_core first.")
        source_revision = str(row[0])

        pms_rows, tms_rows, ps_rows, ts_rows = _populate_analytics(
            conn, catalog_version, source_revision, role_buckets
        )
        _validate_analytics_reconciliation(conn)
        conn.commit()

    return AnalyticsBuildSummary(
        metric_catalog_version=catalog_version,
        source_revision=source_revision,
        player_match_stats_rows=pms_rows,
        team_match_stats_rows=tms_rows,
        player_stats_rows=ps_rows,
        team_stats_rows=ts_rows,
    )


def main() -> int:
    try:
        dsn = resolve_dsn()
        summary = build_analytics(dsn=dsn)
    except (OSError, ValueError, psycopg.Error) as error:
        print(f"Analytics build failed: {error}", file=sys.stderr)
        return 1

    print(json.dumps(summary.__dict__, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
