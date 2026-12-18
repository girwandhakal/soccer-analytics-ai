"""Retrieve tactical possessions through the application database role."""

import json
import re
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from backend.api.schemas import (
    ChartSpec,
    DatasetColumn,
    DatasetProvenance,
    DatasetSpec,
    SequenceFilters,
    SequenceSearchMode,
    SequenceSearchRequest,
    SequenceSearchResponse,
    SequenceSortBy,
)
from backend.api.visuals import SEQUENCE_COORDINATE_SYSTEM, validate_charts_against_datasets
from backend.services.inference_gateway import (
    SEARCH_DURATION,
    SEARCH_REQUESTS,
    InferenceGateway,
    get_inference_gateway,
)
from data.ingestion.db import resolve_dsn


RRF_K = 60
FALLBACK_NOTE = "Semantic encoder unavailable; showing keyword-matched tactical sequences."
SCOPE_NOTES = {
    "hybrid_vector": "Ranked by tactical text and, when a reference is provided, possession structure.",
    "spatial_similarity": "Ranked by possession structure and tactical text from the reference play.",
    "fts_fallback": FALLBACK_NOTE,
}
METRIC_MODES = {"hybrid_vector": "nl_hybrid", "spatial_similarity": "similar", "fts_fallback": "fts_fallback"}
SORT_SQL: dict[str, str] = {
    "duration_asc": "p.duration_sec ASC, similarity_score DESC, p.possession_uid",
    "duration_desc": "p.duration_sec DESC, similarity_score DESC, p.possession_uid",
    "xg_desc": "p.max_xg DESC, similarity_score DESC, p.possession_uid",
    "passes_desc": "p.pass_count DESC, similarity_score DESC, p.possession_uid",
    "passes_asc": "p.pass_count ASC, similarity_score DESC, p.possession_uid",
}
SORT_NOTES: dict[str, str] = {
    "duration_asc": "Ordered by shortest duration.",
    "duration_desc": "Ordered by longest duration.",
    "xg_desc": "Ordered by highest xG.",
    "passes_desc": "Ordered by most passes.",
    "passes_asc": "Ordered by fewest passes.",
}
ON_BALL_TYPES = {"Pass", "Carry", "Dribble", "Shot", "Ball Recovery", "Interception", "Clearance", "Duel"}
SUMMARY_COLUMNS = {
    "rank": "integer", "similarity_score": "number", "possession_uid": "string",
    "match_id": "integer", "match_label": "string", "stage_name": "string", "team_name": "string",
    "minute": "integer", "second": "integer", "duration_sec": "number", "pass_count": "integer",
    "play_pattern": "string", "shot_outcome": "string", "max_xg": "number", "has_360": "boolean",
    "narrative_text": "string", "match_reasons": "string",
}
EVENT_COLUMNS = {
    "possession_uid": "string", "step_index": "integer", "event_id": "string", "type_name": "string",
    "player_name": "string", "is_possession_team": "boolean", "minute": "integer", "second": "integer",
    "x": "number", "y": "number", "end_x": "number", "end_y": "number", "outcome_name": "string",
    "xg": "number", "freeze_frame_json": "string",
}


class SequenceNotFound(ValueError):
    """The requested event or possession has no indexed reference in this edition."""


def _filters_sql(filters: SequenceFilters, revision: str, model_version: str, reference_uid: str | None):
    params = {
        **filters.model_dump(exclude_none=True),
        "dataset_revision": revision,
        "model_version": model_version,
        "reference_uid": reference_uid,
    }
    clauses = [
        "p.period < 5",
        "p.competition_id = %(competition_id)s",
        "p.season_id = %(season_id)s",
        "p.dataset_revision = %(dataset_revision)s",
        "p.model_version = %(model_version)s",
    ]
    for name in ("match_id", "team_id", "play_pattern", "ended_in_shot", "ended_in_goal"):
        if name in params:
            clauses.append(f"p.{name} = %({name})s")
    stage = (filters.stage_name or "").casefold()
    if stage == "knockout":
        clauses.append("p.stage_name <> 'Group Stage'")
    elif stage in {"group", "group stage"}:
        clauses.append("p.stage_name = 'Group Stage'")
    elif stage and stage != "all":
        clauses.append("lower(p.stage_name) = lower(%(stage_name)s)")
    if filters.involved_player_ids:
        clauses.append("p.involved_player_ids @> %(involved_player_ids)s::integer[]")
    if reference_uid:
        clauses.append("p.possession_uid <> %(reference_uid)s")
    return " AND ".join(clauses), params


def _ranked_query(
    where: str, mode: SequenceSearchMode, *, with_spatial: bool,
    sort_by: SequenceSortBy = "relevance", has_query: bool = True,
) -> str:
    metric_order = SORT_SQL.get(sort_by)
    outer_order = (
        metric_order.replace("similarity_score", "ranked.similarity_score")
        if metric_order else "ranked.similarity_score DESC, p.possession_uid"
    )
    if metric_order and (not with_spatial or mode == "fts_fallback"):
        extra_where = ""
        if mode == "fts_fallback" and has_query:
            query = "websearch_to_tsquery('english', %(query)s)"
            score_sql, reason = f"ts_rank_cd(p.narrative_tsv, {query}, 32)", "Keyword match"
            extra_where = f" AND p.narrative_tsv @@ {query}"
        elif has_query:
            score_sql, reason = "(1 - (p.text_embedding <=> %(text_embedding)s::vector))::double precision", "Tactical text"
        else:
            score_sql, reason = "1.0::double precision", "Filtered match"
        ranks = f"""
            SELECT p.possession_uid, {score_sql} AS similarity_score, '{reason}' AS match_reasons
            FROM ai.possession_embeddings p
            WHERE {where}{extra_where}
            ORDER BY {metric_order}
            LIMIT %(top_k)s
        """
    elif mode == "fts_fallback":
        query = "websearch_to_tsquery('english', %(query)s)"
        ranks = f"""
            SELECT p.possession_uid, ts_rank_cd(p.narrative_tsv, {query}, 32) AS similarity_score,
                   'Keyword match' AS match_reasons
            FROM ai.possession_embeddings p
            WHERE {where} AND p.narrative_tsv @@ {query}
            ORDER BY similarity_score DESC, p.possession_uid
            LIMIT %(top_k)s
        """
    else:
        def candidates(column: str, param: str, reason: str, weight: float) -> str:
            # The inner ORDER BY must be the distance alone for HNSW to serve the limit.
            return f"""
                SELECT possession_uid,
                       {weight} / ({RRF_K} + row_number() OVER (ORDER BY distance, possession_uid)) AS score,
                       '{reason}' AS reason
                FROM (
                    SELECT p.possession_uid, p.{column} <=> %({param})s::vector AS distance
                    FROM ai.possession_embeddings p
                    WHERE {where}
                    ORDER BY distance LIMIT %(candidate_limit)s
                ) nearest
            """

        text_weight = 0.30 if mode == "spatial_similarity" else 0.70 if with_spatial else 1.0
        branches = [candidates("text_embedding", "text_embedding", "Tactical text", text_weight)]
        if with_spatial:
            branches.append(candidates("spatial_vector", "spatial_vector", "Possession structure", round(1 - text_weight, 2)))
        ranked_candidates = " UNION ALL ".join(branches)
        # Metric sorting can reorder the similar candidate pool before the final limit.
        rank_limit = "candidate_limit" if metric_order else "top_k"
        ranks = f"""
            SELECT possession_uid, SUM(score)::double precision AS similarity_score,
                   string_agg(reason, ', ' ORDER BY reason) AS match_reasons
            FROM ({ranked_candidates}) candidates
            GROUP BY possession_uid
            ORDER BY similarity_score DESC, possession_uid
            LIMIT %({rank_limit})s
        """

    return f"""
        WITH ranked AS ({ranks})
        SELECT p.possession_uid, p.match_id, home.team_name || ' vs ' || away.team_name AS match_label,
               p.stage_name, p.team_name, p.start_minute AS minute, p.start_second AS second,
               p.duration_sec, p.pass_count, p.play_pattern, p.shot_outcome, p.max_xg, p.has_360,
               p.narrative_text, p.event_sequence, ranked.similarity_score, ranked.match_reasons
        FROM ranked
        JOIN ai.possession_embeddings p USING (possession_uid)
        JOIN core.matches m ON m.match_id = p.match_id
        JOIN core.teams home ON home.team_id = m.home_team_id
        JOIN core.teams away ON away.team_id = m.away_team_id
        ORDER BY {outer_order}
        LIMIT %(top_k)s
    """


def _dataset(dataset_id: str, title: str, columns: dict, rows: list[dict], provenance: DatasetProvenance) -> DatasetSpec:
    return DatasetSpec(
        id=dataset_id, title=title, rows=rows, provenance=provenance,
        columns=[
            DatasetColumn(key=key, label="xG" if key == "xg" else key.replace("_", " ").capitalize(), type=kind)
            for key, kind in columns.items()
        ],
    )


def _response(
    rows: list[dict], filters: SequenceFilters, revision: str, model_version: str, mode: SequenceSearchMode,
    sort_by: SequenceSortBy = "relevance",
) -> SequenceSearchResponse:
    summaries, events = [], []
    for rank, row in enumerate(rows, 1):
        summaries.append({
            **{key: row[key] for key in SUMMARY_COLUMNS if key != "rank"},
            "rank": rank,
        })
        steps = sorted(row["event_sequence"], key=lambda event: event["event_index"])
        for step in steps:
            if step["type_name"] not in ON_BALL_TYPES and not step.get("freeze_frame"):
                continue
            frame = step.get("freeze_frame")
            events.append({
                **{key: step.get(key) for key in EVENT_COLUMNS},
                "possession_uid": row["possession_uid"],
                "step_index": step["event_index"],
                "freeze_frame_json": json.dumps(frame, separators=(",", ":")) if frame else None,
            })

    scope_note = SORT_NOTES.get(sort_by, SCOPE_NOTES[mode])
    if sort_by != "relevance" and mode == "fts_fallback":
        scope_note = f"{scope_note} {FALLBACK_NOTE}"
    provenance = DatasetProvenance(
        competition_id=filters.competition_id, season_id=filters.season_id,
        dataset_revision=revision, coordinate_system=SEQUENCE_COORDINATE_SYSTEM,
        scope_note=f"{scope_note} ({mode})",
    )
    datasets = [
        _dataset("sequence_summary", "Ranked possessions", SUMMARY_COLUMNS, summaries, provenance),
        _dataset("sequence_events", "Possession events", EVENT_COLUMNS, events, provenance),
    ]
    chart = ChartSpec(
        id="sequence_map", type="sequence_map", title="Tactical Sequences",
        data_source=datasets[0].id, secondary_data_source=datasets[1].id, pitch_mode="full",
    )
    return SequenceSearchResponse(
        datasets=datasets, charts=validate_charts_against_datasets([chart], datasets),
        search_mode=mode, scope_note=scope_note, model_version=model_version,
    )


def _index_revision(conn, filters: SequenceFilters) -> str:
    edition = conn.execute(
        """
        SELECT source_revision FROM core.competition_editions
        WHERE competition_id = %s AND season_id = %s
        """,
        (filters.competition_id, filters.season_id),
    ).fetchone()
    if not edition:
        raise SequenceNotFound("Tournament edition is unavailable.")
    return edition["source_revision"]


def _read_connection(dsn: str | None):
    return psycopg.connect(resolve_dsn(dsn), row_factory=dict_row, connect_timeout=2)


def _start_read(conn) -> None:
    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    conn.execute("SET LOCAL statement_timeout = '2000ms'")


def _search(request: SequenceSearchRequest, dsn: str | None, gateway: InferenceGateway) -> SequenceSearchResponse:
    mode: SequenceSearchMode = "spatial_similarity" if request.reference_possession_uid and not request.query else "hybrid_vector"
    query, reference_uid = request.query, request.reference_possession_uid
    filters = request.filters
    with _read_connection(dsn) as conn:
        _start_read(conn)
        revision = _index_revision(conn, filters)
        canonical = request.model_dump(mode="json", exclude_none=True)
        canonical["filters"]["involved_player_ids"] = sorted(set(filters.involved_player_ids))
        # Preserve case in quoted or keyword expressions while normalizing surrounding whitespace.
        cache_key = gateway.cache_search_key(revision, json.dumps(canonical, sort_keys=True, separators=(",", ":")))
        cached = gateway.cache_get(cache_key, "search", SequenceSearchResponse.model_validate)
        if cached is not None:
            return cached.model_copy(update={"cache_hit": True})

        where, params = _filters_sql(filters, revision, gateway.model_version, reference_uid)
        params.update(top_k=request.top_k, candidate_limit=max(request.top_k * 5, 40), query=query)
        if reference_uid:
            reference = conn.execute(
                """
                SELECT text_embedding::text AS text_embedding, spatial_vector::text AS spatial_vector
                FROM ai.possession_embeddings p
                WHERE p.possession_uid = %(reference_uid)s AND p.period < 5
                  AND p.competition_id = %(competition_id)s AND p.season_id = %(season_id)s
                  AND p.dataset_revision = %(dataset_revision)s AND p.model_version = %(model_version)s
                """,
                params,
            ).fetchone()
            if reference is None:
                raise SequenceNotFound("This possession is unavailable in the tactical index.")
            params.update(reference)

        if query:
            embedded = gateway.embed(query)
            if embedded.fts_fallback:
                mode = "fts_fallback"
            else:
                params["text_embedding"] = json.dumps(embedded.vector)

        with SEARCH_DURATION.labels("pgvector_query").time():
            if mode != "fts_fallback" and (reference_uid or request.sort_by == "relevance"):
                conn.execute("SET LOCAL hnsw.iterative_scan = strict_order;")
            sql = _ranked_query(
                where, mode, with_spatial=bool(reference_uid),
                sort_by=request.sort_by, has_query=bool(query),
            )
            rows = conn.execute(sql, params).fetchall()

    result = _response(rows, filters, revision, gateway.model_version, mode, request.sort_by)
    # A transient fallback must not hide encoder recovery behind the hour-long result cache.
    if mode != "fts_fallback":
        gateway.cache_search(cache_key, result.model_dump(mode="json"))
    return result


def search_tactical_sequences(
    query: str | None = None, filters: SequenceFilters | None = None,
    reference_possession_uid: str | None = None, top_k: int = 5, *,
    sort_by: SequenceSortBy = "relevance", dsn: str | None = None, gateway: InferenceGateway | None = None,
) -> SequenceSearchResponse:
    request = SequenceSearchRequest(
        query=query, filters=filters or SequenceFilters(),
        reference_possession_uid=reference_possession_uid, top_k=top_k, sort_by=sort_by,
    )
    with SEARCH_DURATION.labels("total").time():
        try:
            result = _search(request, dsn, gateway or get_inference_gateway())
        except (ValueError, psycopg.Error):
            SEARCH_REQUESTS.labels("nl_hybrid" if query else "similar", "error").inc()
            raise
    SEARCH_REQUESTS.labels(METRIC_MODES[result.search_mode], "ok").inc()
    return result


def find_similar_sequences(
    possession_uid: str, filters: SequenceFilters | None = None, top_k: int = 5, *,
    dsn: str | None = None, gateway: InferenceGateway | None = None,
) -> SequenceSearchResponse:
    if not re.fullmatch(r"[0-9]+_[0-9]+", possession_uid):
        # Shot maps already expose event UUIDs, including stored dashboard snapshots.
        try:
            event_id = UUID(possession_uid)
        except ValueError as exc:
            raise SequenceNotFound("Unknown possession or shot.") from exc
        with _read_connection(dsn) as conn:
            _start_read(conn)
            row = conn.execute(
                "SELECT match_id, possession FROM core.events WHERE event_id = %s AND period < 5 AND type_id = 16",
                (event_id,),
            ).fetchone()
        if row is None:
            raise SequenceNotFound("This shot is unavailable in the tactical index.")
        possession_uid = f"{row['match_id']}_{row['possession']}"
    return search_tactical_sequences(
        filters=filters, reference_possession_uid=possession_uid, top_k=top_k, dsn=dsn, gateway=gateway,
    )


def resolve_goal_reference(match_id: int, team_id: int, ordinal: int, *, dsn: str | None = None) -> str:
    with _read_connection(dsn) as conn:
        _start_read(conn)
        row = conn.execute(
            """
            SELECT e.possession FROM core.shots s
            JOIN core.events e ON e.event_id = s.event_id
            WHERE s.match_id = %s AND s.team_id = %s AND s.period < 5 AND s.outcome_name = 'Goal'
            ORDER BY e.event_index OFFSET %s LIMIT 1
            """,
            (match_id, team_id, ordinal - 1),
        ).fetchone()
    if row is None:
        raise SequenceNotFound("No goal matches the reference in that match.")
    return f"{match_id}_{row['possession']}"


def tactical_db_status(dsn: str | None = None) -> dict[str, Any]:
    with _read_connection(dsn) as conn:
        _start_read(conn)
        row = conn.execute(
            """
            SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'vector') AS pgvector,
                   to_regclass('ai.possession_embeddings') IS NOT NULL AS has_index
            """
        ).fetchone()
        count = (
            conn.execute("SELECT count(*) AS count FROM ai.possession_embeddings WHERE period < 5").fetchone()["count"]
            if row["has_index"] else 0
        )
    return {"pgvector": row["pgvector"], "indexed_sequence_count": count}
