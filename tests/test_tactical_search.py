"""Verify filtered retrieval orchestration, REST, and the tactical chat route."""

import json
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from backend.agents import graph
from backend.api.main import create_app
from backend.api.schemas import SequenceFilters
from backend.services.inference_gateway import EmbeddingResult, InferenceGateway
from backend.tools import search_sequences


SHOT_ID = "1a942afa-6dd5-4dcc-8c37-fe52e21d680b"
RESULT_ROW = {
    "possession_uid": "101_12", "match_id": 101, "match_label": "Argentina vs France", "stage_name": "Final",
    "team_name": "Argentina", "minute": 35, "second": 19, "duration_sec": 7.0, "pass_count": 3,
    "play_pattern": "From Counter", "shot_outcome": "Goal", "max_xg": 0.42, "has_360": True,
    "narrative_text": "Counter-attack ending in a goal.", "match_reasons": "Tactical text",
    "similarity_score": 0.016, "event_sequence": [
        {"type_name": "Shot", "event_index": 12, "event_id": SHOT_ID, "minute": 36, "second": 4,
         "is_possession_team": True, "x": 110, "y": 40, "xg": 0.42,
         "freeze_frame": [{"location": [119, 40], "teammate": False, "keeper": True}]},
        {"type_name": "Pass", "event_index": 11, "event_id": "pass", "x": 70, "y": 35, "end_x": 110, "end_y": 40},
    ],
}


class FixtureDB:
    def __init__(self):
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def execute(self, sql, params=None):
        self.queries.append((sql, params))
        cursor = Mock()
        if "source_revision" in sql:
            cursor.fetchone.return_value = {"source_revision": "wc22-test"}
        elif "SELECT text_embedding::text" in sql:
            cursor.fetchone.return_value = {"text_embedding": "[1,0]", "spatial_vector": "[0,1]"}
        elif "FROM core.events WHERE event_id" in sql:
            cursor.fetchone.return_value = {"match_id": 101, "possession": 7}
        elif "pg_extension" in sql:
            cursor.fetchone.return_value = {"pgvector": True, "has_index": True}
        elif "SELECT count(*)" in sql:
            cursor.fetchone.return_value = {"count": 101}
        elif "WITH ranked" in sql:
            cursor.fetchall.return_value = [RESULT_ROW]
        return cursor

    def ranking(self):
        return next((sql, params) for sql, params in reversed(self.queries) if "WITH ranked" in sql)


@pytest.fixture
def search_stack(monkeypatch):
    database = FixtureDB()
    monkeypatch.setattr(search_sequences, "_read_connection", lambda _dsn: database)
    cache = Mock()
    entries = {}
    cache.get.side_effect = entries.get
    cache.set.side_effect = lambda key, value, **_: entries.update({key: value})
    gateway = InferenceGateway("http://encoder:3001", 500, "test-v1", cache=cache)
    embed = Mock(return_value=EmbeddingResult([1.0] + [0.0] * 383))
    monkeypatch.setattr(gateway, "embed", embed)
    monkeypatch.setattr(search_sequences, "get_inference_gateway", lambda: gateway)
    return database, gateway


def test_hybrid_weights_prefilters_and_search_result_cache(search_stack):
    db, gateway = search_stack
    filters = SequenceFilters(team_id=779, stage_name="Knockout", ended_in_goal=True, involved_player_ids=[1, 2])
    def search():
        return search_sequences.search_tactical_sequences("counter", filters, "101_7", top_k=3)

    first, second = search(), search()
    assert first.search_mode == "hybrid_vector"
    assert first.cache_hit is False and second.cache_hit is True
    assert first.datasets == second.datasets
    assert [row["step_index"] for row in first.datasets[1].rows] == [11, 12]
    assert json.loads(first.datasets[1].rows[1]["freeze_frame_json"])[0]["keeper"]
    assert gateway.embed.call_count == 1
    key = gateway.cache.set.call_args.args[0]
    assert key.startswith("seq_search:wc22-test:test-v1:")
    assert gateway.cache.set.call_args.kwargs["ex"] == 3600

    assert any("SET LOCAL hnsw.iterative_scan = strict_order" in sql for sql, _ in db.queries)
    sql, params = db.ranking()
    assert "0.7 / (60 +" in sql and "0.3 / (60 +" in sql
    for clause in (
        "p.period < 5", "p.team_id = %(team_id)s", "p.stage_name <> 'Group Stage'",
        "p.ended_in_goal = %(ended_in_goal)s", "p.possession_uid <> %(reference_uid)s",
        "p.involved_player_ids @> %(involved_player_ids)s::integer[]",
    ):
        # Both candidate lists are filtered before limiting or combining them.
        assert sql.count(clause) == 2
    assert params["team_id"] == 779 and params["ended_in_goal"] is True
    assert params["candidate_limit"] == 40 and params["top_k"] == 3


def test_keyword_fallback_matches_sql_and_discloses_scope(search_stack):
    db, gateway = search_stack
    gateway.embed.return_value = EmbeddingResult()
    result = search_sequences.search_tactical_sequences("counter", SequenceFilters(ended_in_shot=True))
    assert result.search_mode == "fts_fallback"
    assert result.scope_note == search_sequences.FALLBACK_NOTE
    assert "(fts_fallback)" in result.datasets[0].provenance.scope_note
    sql, params = db.ranking()
    assert "ts_rank_cd" in sql and "websearch_to_tsquery" in sql and "p.narrative_tsv @@" in sql
    assert "p.ended_in_shot = %(ended_in_shot)s" in sql
    assert params["query"] == "counter"
    assert not any("hnsw.iterative_scan" in statement for statement, _ in db.queries)
    gateway.cache.set.assert_not_called()


def test_rest_similar_accepts_shot_uuid_without_encoder(search_stack):
    db, gateway = search_stack
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/sequences/" + SHOT_ID + "/similar?team_id=779&ended_in_goal=true")
        assert response.status_code == 200
        assert response.json()["search_mode"] == "spatial_similarity"
        bad_request = client.post("/api/v1/sequences/search", json={"query": "   "})
        assert bad_request.status_code == 422
        natural = client.post("/api/v1/sequences/search", json={"query": "counter"})
        assert natural.status_code == 200
        assert natural.json()["charts"][0]["type"] == "sequence_map"
    gateway.embed.assert_called_once_with("counter")
    sql, params = next((sql, params) for sql, params in db.queries if "WITH ranked" in sql)
    assert "0.3 / (60 +" in sql and "0.7 / (60 +" in sql
    assert params["reference_uid"] == "101_7"
    assert params["team_id"] == 779 and params["ended_in_goal"] is True


def test_status_and_metrics(search_stack, monkeypatch):
    _, gateway = search_stack
    xpass_status = {
        "ready": True,
        "circuit_breaker": "closed",
        "model_version": "soccer-xpass-v4",
        "model_alias": "champion",
        "mlflow_run_id": "run-1234",
        "available_aliases": ["challenger", "champion"],
    }
    monkeypatch.setattr("backend.api.main.get_inference_gateway", lambda: gateway)
    monkeypatch.setattr("backend.api.main.get_xpass_gateway", lambda: Mock(readiness=Mock(return_value=xpass_status)))
    monkeypatch.setattr(gateway, "_encoder_request", Mock(return_value={"status": "ready"}))
    gateway.cache.ping.return_value = True
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/system/status").json() == {
            "pgvector": True, "valkey": True, "bentoml": True, "indexed_sequence_count": 101,
            "circuit_breaker": "closed", "model_version": "test-v1", "xpass_scorer": xpass_status,
        }
        assert "inference_circuit_breaker_state" in client.get("/metrics").text


def test_chat_routes_and_preserves_reference_and_new_stage(search_stack, monkeypatch):
    db, gateway = search_stack
    gateway.embed.return_value = EmbeddingResult()
    plans = iter([
        graph.TurnPlan(
            intent="tactical_search", team_queries=["Argentina"], match_stage_hint="Final",
            tactical_query="counter-attack", reference_shot_hint="2nd goal",
        ),
        graph.TurnPlan(intent="tactical_search", stage_filter="knockout"),
    ])
    model = Mock()
    model.with_structured_output.return_value.invoke.side_effect = lambda *_args, **_kwargs: next(plans)
    resolve_goal = Mock(return_value="101_7")
    monkeypatch.setattr(graph, "resolve_goal_reference", resolve_goal)
    monkeypatch.setattr(graph, "_resolve_match_id_for_spatial", lambda *_: 101)
    monkeypatch.setattr(graph, "resolve_entity", lambda *_, **__: Mock(
        status="resolved", matches=[{"team_id": 779, "team_name": "Argentina"}],
    ))
    monkeypatch.setattr(graph, "_load_session", lambda _state, _dsn: {})
    monkeypatch.setattr(graph, "_save_turn", lambda _state, _dsn: {})
    app = graph.build_analyst_graph(model)
    first = app.invoke({"user_message": "Find counter-attacks similar to Argentina's 2nd goal in the final"})
    assert first["status"] == "partial"
    assert "36:04 (0.42 xG)" in first["answer_markdown"]
    assert search_sequences.FALLBACK_NOTE in first["answer_markdown"]
    resolve_goal.assert_called_once_with(101, 779, 2, dsn=None)
    follow_up = {"user_message": "Only knockout stage", "resolved_entities": first["resolved_entities"],
                 "effective_filters": first["effective_filters"]}
    chunks = list(app.stream(follow_up, stream_mode=["custom", "updates"]))
    assert any(mode == "custom" and chunk.get("stage") == "run_tactical_search" for mode, chunk in chunks)
    assert any(mode == "custom" and chunk.get("type") == "visuals" for mode, chunk in chunks)
    ranked, params = db.ranking()
    assert params["reference_uid"] == "101_7" and params["query"] == "counter-attack"
    assert "p.stage_name <> 'Group Stage'" in ranked
    assert resolve_goal.call_count == 1


def test_metric_sort_without_query_skips_encoder_and_orders_by_metric(search_stack):
    db, gateway = search_stack
    filters = SequenceFilters(team_id=771, play_pattern="From Counter", ended_in_shot=True)
    result = search_sequences.search_tactical_sequences(
        None, filters, top_k=1, sort_by="duration_asc",
    )
    assert result.search_mode == "hybrid_vector"
    assert result.scope_note == "Ordered by shortest duration."
    gateway.embed.assert_not_called()
    assert not any("hnsw.iterative_scan" in sql for sql, _ in db.queries)
    sql, params = db.ranking()
    assert "ORDER BY p.duration_sec ASC" in sql
    assert "p.play_pattern = %(play_pattern)s" in sql
    assert "p.ended_in_shot = %(ended_in_shot)s" in sql
    assert params["top_k"] == 1


def test_metric_sort_reorders_similar_candidates_before_final_limit(search_stack):
    db, gateway = search_stack
    result = search_sequences.search_tactical_sequences(
        reference_possession_uid="101_7", top_k=3, sort_by="xg_desc",
    )
    assert result.search_mode == "spatial_similarity"
    assert result.scope_note == "Ordered by highest xG."
    gateway.embed.assert_not_called()
    sql, params = db.ranking()
    assert "p.spatial_vector <=>" in sql
    assert "ORDER BY p.max_xg DESC, ranked.similarity_score DESC" in sql
    assert "LIMIT %(candidate_limit)s" in sql
    assert sql.strip().endswith("LIMIT %(top_k)s")
    assert params["top_k"] == 3


def test_chat_superlative_requests_single_metric_sorted_sequence(search_stack, monkeypatch):
    db, gateway = search_stack
    plan = graph.TurnPlan(
        intent="tactical_search", team_queries=["France"],
        play_pattern_filter="From Counter", sequence_outcome_filter="shot",
        tactical_top_k=1, tactical_sort_by="duration_asc",
    )
    model = Mock()
    model.with_structured_output.return_value.invoke.return_value = plan
    monkeypatch.setattr(graph, "resolve_entity", lambda *_, **__: Mock(
        status="resolved", matches=[{"team_id": 771, "team_name": "France"}],
    ))
    monkeypatch.setattr(graph, "_load_session", lambda _state, _dsn: {})
    monkeypatch.setattr(graph, "_save_turn", lambda _state, _dsn: {})
    app = graph.build_analyst_graph(model)
    result = app.invoke({"user_message": "show me the quickest counter attack from France leading to a shot"})
    assert result["status"] == "answered"
    assert "The quickest counter-attack by **Argentina**" in result["answer_markdown"]
    assert "**7.0s**" in result["answer_markdown"]
    assert "Ordered by shortest duration." not in result["answer_markdown"]
    gateway.embed.assert_not_called()
    ranked, params = db.ranking()
    assert "ORDER BY p.duration_sec ASC" in ranked
    assert params["top_k"] == 1
    assert params["team_id"] == 771
    assert params["play_pattern"] == "From Counter"
    assert params["ended_in_shot"] is True
