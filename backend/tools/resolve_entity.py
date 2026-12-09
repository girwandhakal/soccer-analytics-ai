"""Deterministic player and team entity resolution against analytics.*."""

from dataclasses import dataclass
from typing import Any, Literal
import unicodedata

from backend.sql.executor import execute_readonly_sql


@dataclass(frozen=True)
class EntityResolution:
    query: str
    entity_type: Literal["player", "team"]
    status: Literal["resolved", "ambiguous", "not_found"]
    matches: list[dict[str, Any]]


def normalize_text(text: str) -> str:
    """Lowercase and strip accents for accent-insensitive name matching."""
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def match_entity_candidates(
    query: str,
    candidates: list[dict[str, Any]],
    name_key: str,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Rank candidates by exact normalized match, then token-subset match."""
    norm_q = normalize_text(query)
    if not norm_q:
        return []
    q_tokens = norm_q.split()

    exact: list[dict[str, Any]] = []
    partial: list[dict[str, Any]] = []
    for item in candidates:
        norm_name = normalize_text(str(item[name_key]))
        if norm_name == norm_q:
            exact.append(item)
        elif all(tok in norm_name for tok in q_tokens):
            partial.append(item)

    if exact:
        return exact[:limit]
    return partial[:limit]


def resolve_entity(
    query: str,
    entity_type: Literal["player", "team"],
    dsn: str | None = None,
    limit: int = 5,
) -> EntityResolution:
    """Resolve a player or team name/alias to canonical IDs in analytics.*."""
    if entity_type == "player":
        result = execute_readonly_sql(
            """
            SELECT player_id, player_name, team_id, team_name, role_bucket, minutes_played
            FROM analytics.player_stats
            ORDER BY minutes_played DESC, player_name ASC
            """,
            dsn=dsn,
            max_rows=1000,
        )
        name_key = "player_name"
    elif entity_type == "team":
        result = execute_readonly_sql(
            """
            SELECT team_id, team_name, matches_played
            FROM analytics.team_stats
            ORDER BY team_name ASC
            """,
            dsn=dsn,
            max_rows=100,
        )
        name_key = "team_name"
    else:
        raise ValueError(f"Unsupported entity_type: {entity_type!r}")

    matches = match_entity_candidates(query, result.rows, name_key=name_key, limit=limit)
    if not matches:
        status: Literal["resolved", "ambiguous", "not_found"] = "not_found"
    elif len(matches) == 1:
        status = "resolved"
    else:
        status = "ambiguous"
    return EntityResolution(
        query=query,
        entity_type=entity_type,
        status=status,
        matches=matches,
    )
