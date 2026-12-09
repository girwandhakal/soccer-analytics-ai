"""Render the approved analytics.* schema and metric catalog for SQL generation."""

from functools import lru_cache
import json
from pathlib import Path

from data.ingestion.db import PROJECT_ROOT


ANALYTICS_MIGRATION_PATH = PROJECT_ROOT / "data" / "migrations" / "003_create_analytics_schema.sql"
METRIC_CATALOG_PATH = PROJECT_ROOT / "data" / "metrics" / "catalog.json"

STAGE_NAMES: tuple[str, ...] = (
    "Group Stage",
    "Round of 16",
    "Quarter-finals",
    "Semi-finals",
    "3rd Place Final",
    "Final",
)

RELATION_GRAINS: dict[str, str] = {
    "analytics.player_match_stats": "One row per (match_id, team_id, player_id) for appearing players (period < 5).",
    "analytics.team_match_stats": "One row per (match_id, team_id) for each match and team (period < 5).",
    "analytics.player_stats": "One row per (competition_id, season_id, team_id, player_id) tournament totals, per-90s, and positional percentiles.",
    "analytics.team_stats": "One row per (competition_id, season_id, team_id) tournament totals and W/D/L record.",
    "analytics.v_shots": "One row per shot event (includes period = 5 shootout penalties; filter period < 5 for standard stats).",
    "analytics.v_passes": "One row per pass event with is_completed and is_progressive flags (filter period < 5 for standard stats).",
    "analytics.v_match_timeline": "One row per match event ordered by (match_id, event_index).",
}


@lru_cache(maxsize=1)
def build_schema_context(
    migration_path: Path = ANALYTICS_MIGRATION_PATH,
    catalog_path: Path = METRIC_CATALOG_PATH,
) -> str:
    """Return formatted PostgreSQL DDL, grain notes, and metric catalog definitions."""
    ddl_sql = migration_path.read_text(encoding="utf-8").strip()
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))

    grains_block = "\n".join(
        f"- {name}: {desc}" for name, desc in RELATION_GRAINS.items()
    )
    metrics_block = "\n".join(
        f"- {name}: {spec['formula']}"
        for name, spec in catalog.get("metrics", {}).items()
    )
    roles_block = "\n".join(
        f"- {bucket}: {', '.join(positions)}"
        for bucket, positions in catalog.get("role_buckets", {}).items()
    )

    return (
        "## Approved PostgreSQL Schema (analytics.* only)\n"
        f"{grains_block}\n\n"
        f"Valid stage_name values: {', '.join(STAGE_NAMES)}\n"
        "Knockout filter: stage_name <> 'Group Stage'\n"
        "Edition scope: competition_id = 43 AND season_id = 106\n\n"
        f"### DDL\n```sql\n{ddl_sql}\n```\n\n"
        f"## Metric Catalog ({catalog.get('version', 'v1.0.0')})\n"
        f"{metrics_block}\n\n"
        "### Role Buckets (role_bucket)\n"
        f"{roles_block}\n"
    )
