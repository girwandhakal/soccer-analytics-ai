"""Read-only PostgreSQL queries for health checks and competition editions."""

from typing import Any

import psycopg
from psycopg.rows import dict_row

from backend.sql.executor import serialize_value
from data.ingestion.db import resolve_dsn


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
