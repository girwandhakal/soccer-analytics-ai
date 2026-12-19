"""Tactical sequence contracts and optional live database and encoder checks."""

import io
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
import psycopg
import pytest

from data.ingestion.build_sequences import (
    FEATURES,
    FRAME_FEATURE,
    backfill,
    fit_spatial_vectors,
    http_embedder,
    sequences_from_events,
    text_vectors_for_batch,
    validate_vectors,
)
from data.ingestion.migrate import apply_migrations
from services.tactical_encoder.export_onnx import (
    DIMENSION,
    MODEL_NAME,
    MODEL_REVISION,
    MODEL_VERSION,
    QUERY_PREFIX,
)


def event(index: int, **overrides) -> dict:
    return {
        "event_id": f"event-{index}", "event_index": index, "match_id": 7, "possession": 12,
        "period": 2, "minute": 63, "second": index, "clock": 1080.0 + index,
        "type_name": "Pass", "possession_team_id": 1, "team_id": 1,
        "player_id": 10, "player_name": "Passer", "play_pattern_name": "From Counter",
        "under_pressure": False, "counterpress": False, "x": 65.0, "y": 12.0,
        "end_x": 98.0, "end_y": 35.0, "outcome_name": None, "pass_length": 40.0,
        "pass_type_name": None, "is_cross": False, "cut_back": False, "switch": False,
        "through_ball": False, "xg": None, "body_part_name": None, "freeze_frame": None,
        "competition_id": 43, "season_id": 106, "stage_name": "Final", "source_revision": "snapshot",
        "home_team_id": 1, "home_team_name": "Home", "away_team_id": 2, "away_team_name": "Away",
    } | overrides


def test_keeps_two_actions_or_a_shot_and_excludes_shootouts():
    events = [
        event(1, type_name="Half Start", possession=1),
        event(2, possession=2),
        event(3, possession=3, type_name="Shot", outcome_name="Saved", xg=0.13),
        event(4, possession=4), event(5, possession=4, type_name="Carry"),
        event(6, possession=5, type_name="Shot", period=5, outcome_name="Goal"),
        event(7, match_id=8, possession=4, type_name="Shot", outcome_name="Goal", xg=0.42),
    ]
    result = list(sequences_from_events(events))
    assert [sequence.row["possession_uid"] for sequence in result] == ["7_3", "7_4", "8_4"]
    assert [(s.row["ended_in_shot"], s.row["ended_in_goal"]) for s in result] == [
        (True, False), (False, False), (True, True)
    ]


def test_orientation_replay_and_feature_order():
    frame = [
        {"location": [15.0, 12.0], "teammate": True, "actor": True, "keeper": True},
        {"location": [45.0, 60.0], "teammate": False, "actor": False, "keeper": False},
    ]
    recovery = event(1, type_name="Ball Recovery", x=60.0, y=20.0, counterpress=True)
    passing = event(2, switch=True, through_ball=True, cut_back=True, is_cross=True)
    carry = event(3, type_name="Carry", x=98.0, y=35.0, end_x=101.0, end_y=39.0, under_pressure=True)
    shot = event(
        4, type_name="Shot", player_id=11, player_name="Shooter", x=104.0, y=45.0,
        outcome_name="Goal", xg=0.35, body_part_name="Left Foot", under_pressure=True
    )
    clearance = event(
        5, type_name="Clearance", team_id=2, player_id=12, x=20.0, y=30.0,
        end_x=45.0, end_y=50.0, freeze_frame=frame
    )
    [sequence] = sequences_from_events([recovery, passing, carry, shot, clearance])
    summary = sequence.row
    steps = summary["event_sequence"]
    assert [step["event_index"] for step in steps] == [1, 2, 3, 4, 5]
    assert steps[-1] == {
        "event_id": "event-5", "event_index": 5, "type_name": "Clearance", "team_id": 2,
        "is_possession_team": False, "player_id": 12, "player_name": "Passer", "minute": 63,
        "second": 5, "x": 100.0, "y": 50.0, "end_x": 75.0, "end_y": 30.0,
        "outcome_name": None, "xg": None, "freeze_frame": [
            {"location": (105.0, 68.0), "teammate": False, "actor": True, "keeper": True},
            {"location": (75.0, 20.0), "teammate": True, "actor": False, "keeper": False},
        ],
    }
    assert summary["has_360"] is True
    assert summary["primary_player_name"] == "Shooter"
    assert summary["involved_player_ids"] == [10, 11, 12]
    assert summary["max_xg"] == 0.35
    assert sequence.features == pytest.approx((
        0.5, 0.25, 104 / 120, 45 / 80, 44 / 120, 25 / 80, 45.0,
        np.hypot(44, 25) / 45, 4.0, 11.25, 1, 1, 1, 0, 40, 40, 1, 1, 1, 1, 0.5, 1, 1, 0.35
    ))
    narrative = summary["narrative_text"]
    for text in (
        "P2 63:01–63:05", "middle third, left half-space", "opponent box", "+40m forward and 23m lateral",
        "high press turnover", "line-breaking switch", "through ball", "cut-back",
        "cross", "counter-attack", "under heavy pressure", "360 context",
        "Ended in Goal (Left Foot, 0.35 xG) by Shooter",
    ):
        assert text in narrative
    assert frame[0]["location"] == [15.0, 12.0]


def test_end_uses_last_attacking_event_location_and_pass_rules():
    restart = event(1, pass_type_name="Corner", x=120.0, y=1.0, end_x=110.0, end_y=35.0)
    step = event(2, type_name="Dribble", x=107.0, y=34.0)
    defender = event(3, type_name="Duel", team_id=2, x=10.0, y=30.0)
    [sequence] = sequences_from_events([restart, step, defender])
    assert sequence.features[2:4] == pytest.approx((107 / 120, 34 / 80))
    assert sequence.row["progressive_pass_count"] == 0
    assert "penalty box entry without shot" in sequence.row["narrative_text"]
    assert not sequence.row["has_360"]


def test_scaler_imputes_median_and_handles_zero_and_constant_features():
    a, b, c = ([0.0] * len(FEATURES) for _ in range(3))
    a[0], b[0], c[0] = 0.0, 0.5, 1.0
    a[FRAME_FEATURE], b[FRAME_FEATURE], c[FRAME_FEATURE] = 1.0, np.nan, 5.0
    vectors, artifact = fit_spatial_vectors([tuple(a), tuple(b), tuple(c)])
    assert artifact["feature_names"] == list(FEATURES)
    assert artifact["defenders_ahead_at_end_median"] == 3.0
    assert artifact["mean"][FRAME_FEATURE] == 3.0
    assert artifact["scale"][1] == 1.0
    assert vectors.dtype == np.float32
    validate_vectors(vectors, 3, 24)
    np.testing.assert_allclose(vectors[0], -vectors[2])
    assert vectors[1, 0] == 1.0
    _, artifact = fit_spatial_vectors([tuple(b)])
    assert artifact["defenders_ahead_at_end_median"] == 0.0


@pytest.mark.parametrize("bad_value", [np.nan, np.inf, 0.0, 0.5])
def test_vector_validation_rejects_invalid_norms(bad_value):
    vector = np.zeros((1, DIMENSION), dtype=np.float32)
    vector[0, 0] = bad_value
    with pytest.raises(ValueError, match="unit-length"):
        validate_vectors(vector, 1, DIMENSION)


def test_http_embedder_sends_document_mode_and_checks_lineage(monkeypatch):
    class Response:
        def __enter__(self):
            return io.StringIO(json.dumps({
                "embeddings": [[1.0] + [0.0] * (DIMENSION - 1)], "dimension": DIMENSION,
                "model_version": MODEL_VERSION,
            }))

        def __exit__(self, *args):
            return None

    def open_request(req, timeout):
        assert req.full_url == "http://localhost:3001/v1/embed"
        assert json.loads(req.data) == {"texts": ["cut-back"], "is_query": False, "normalize": True}
        assert timeout > 0
        return Response()

    monkeypatch.setattr("data.ingestion.build_sequences.urlopen", open_request)
    validate_vectors(http_embedder("http://localhost:3001/", MODEL_VERSION)(["cut-back"]), 1, DIMENSION)
    with pytest.raises(ValueError, match="model version"):
        http_embedder("http://localhost:3001", "stale-model")(["cut-back"])


@pytest.mark.parametrize(("status", "expected_attempts"), [(500, 3), (503, 3), (400, 1)])
def test_http_embedder_retries_only_transient_statuses(monkeypatch, status, expected_attempts):
    attempts = []

    def unavailable(request, timeout):
        attempts.append(request)
        raise HTTPError(request.full_url, status, "encoder error", None, None)

    monkeypatch.setattr("data.ingestion.build_sequences.urlopen", unavailable)
    monkeypatch.setattr("data.ingestion.build_sequences.sleep", lambda _: None)
    with pytest.raises(HTTPError):
        http_embedder("http://localhost:3001", MODEL_VERSION)(["cut-back"])
    assert len(attempts) == expected_attempts


def test_embedding_reuse_keeps_request_order_and_encodes_only_misses():
    vectors = np.eye(2, DIMENSION, dtype=np.float32)
    rows = [
        {"possession_uid": "7_1", "narrative_text": "New run"},
        {"possession_uid": "7_2", "narrative_text": "Set-piece routine"},
    ]

    class Connection:
        def execute(self, query, parameters):
            assert parameters == (["7_1", "7_2"], ["New run", "Set-piece routine"], MODEL_VERSION)
            return [("7_2", json.dumps(vectors[1].tolist()))]

    def embed(texts):
        assert texts == ["New run"]
        return vectors[:1]

    np.testing.assert_array_equal(text_vectors_for_batch(Connection(), rows, embed, MODEL_VERSION), vectors)


@pytest.mark.integration
def test_migration_and_world_cup_backfill_are_idempotent(tmp_path):
    dsn = os.getenv("TACTICAL_TEST_DSN")
    if not dsn:
        pytest.skip("Set TACTICAL_TEST_DSN to a disposable pgvector database with the World Cup core data")
    apply_migrations(dsn)
    assert apply_migrations(dsn) == []

    def fixture_embed(texts):
        assert 1 <= len(texts) <= 32
        vectors = np.zeros((len(texts), DIMENSION), dtype=np.float32)
        vectors[:, 0] = 1.0
        return vectors

    def snapshot(conn):
        return conn.execute("""
            SELECT count(*), count(DISTINCT possession_uid), count(*) FILTER (WHERE ended_in_shot),
                   count(*) FILTER (WHERE period = 5), count(*) FILTER (WHERE
                       abs(vector_norm(text_embedding) - 1) > 1e-5
                       OR abs(vector_norm(spatial_vector) - 1) > 1e-5),
                   count(*) FILTER (WHERE narrative_tsv @@ plainto_tsquery('english', 'counter attack')),
                   array_agg(xmin::text ORDER BY possession_uid)
            FROM ai.possession_embeddings WHERE competition_id = 43 AND season_id = 106
        """).fetchone()

    encoder_url = os.getenv("TACTICAL_TEST_ENCODER_URL")
    embed = http_embedder(encoder_url, MODEL_VERSION) if encoder_url else fixture_embed
    version = MODEL_VERSION if encoder_url else "fixture"
    artifact = tmp_path / "scaler.json"
    count = backfill(dsn, embed, artifact, model_version=version)
    first_scaler = artifact.read_bytes()
    with psycopg.connect(dsn, autocommit=True) as conn:
        assert conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
        assert conn.execute("SELECT has_schema_privilege('analyst_readonly', 'ai', 'USAGE')").fetchone() == (False,)
        assert conn.execute("""
            SELECT bool_or(has_table_privilege('analyst_readonly', oid,
                'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER'))
            FROM pg_class WHERE oid IN ('ai.possession_embeddings'::regclass, 'ai.sequence_search_events'::regclass)
        """).fetchone() == (False,)
        first = snapshot(conn)
        assert first[:5] == (count, count, 1296, 0, 0)
        assert first[5] > 0

        def unexpected_embed(texts):
            pytest.fail("An unchanged possession was embedded again")

        assert backfill(dsn, unexpected_embed, artifact, model_version=version) == count
        assert snapshot(conn) == first
        assert artifact.read_bytes() == first_scaler

        calls = 0

        def fail_after_first_batch(texts):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("encoder unavailable")
            return fixture_embed(texts)

        with pytest.raises(RuntimeError, match="encoder unavailable"):
            backfill(dsn, fail_after_first_batch, artifact, model_version="failed-run")
        assert snapshot(conn) == first
        assert artifact.read_bytes() == first_scaler


@pytest.mark.encoder
def test_onnx_reference_parity():
    directory = os.getenv("TACTICAL_TEST_ONNX_DIR")
    if not directory:
        pytest.skip("Set TACTICAL_TEST_ONNX_DIR to the exported BGE artifacts")
    import torch
    from transformers import AutoModel
    from services.tactical_encoder.service import OnnxEncoder, normalize_embeddings

    torch.set_num_threads(2)
    encoder = OnnxEncoder(Path(directory))
    hf = AutoModel.from_pretrained(MODEL_NAME, revision=MODEL_REVISION).eval()
    texts = [
        "Argentina fast counter-attack, cross and left-footed shot.",
        "A high recovery and two short passes through the middle third.",
        QUERY_PREFIX + "Find cut-backs from the right half-space.",
    ]
    reference_inputs = encoder.tokenizer(texts, padding=True, truncation=True, max_length=512, return_tensors="pt")
    with torch.inference_mode():
        reference = torch.nn.functional.normalize(hf(**reference_inputs).last_hidden_state[:, 0]).numpy()
    actual = normalize_embeddings(encoder.encode(texts))
    validate_vectors(actual, 3, DIMENSION)
    assert np.min(np.sum(actual * reference, axis=1)) >= 0.999
    np.testing.assert_array_equal(actual, normalize_embeddings(encoder.encode(texts)))
    np.testing.assert_allclose(actual[0], normalize_embeddings(encoder.encode(texts[:1]))[0], atol=1e-6)


@pytest.mark.encoder
def test_live_encoder_contract():
    url = os.getenv("TACTICAL_TEST_ENCODER_URL")
    if not url:
        pytest.skip("Set TACTICAL_TEST_ENCODER_URL to the running tactical encoder")

    def request(path, body=None):
        req = Request(
            url + path, data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(req, timeout=30) as response:
            return response.read()

    assert json.loads(request("/healthz")) == {"status": "ok"}
    assert json.loads(request("/readyz")) == {"status": "ready", "model_version": MODEL_VERSION}
    text = "find a direct counter-attack"
    raw = json.loads(request("/v1/embed", {"texts": [text], "normalize": False}))
    assert raw["model_name"] == MODEL_NAME
    assert raw["model_version"] == MODEL_VERSION
    assert raw["dimension"] == DIMENSION
    assert raw["elapsed_ms"] >= 0
    narrative = "A high press turnover led to a switch and a cut-back from the right wing. " * 5
    texts = [text] + [f"{narrative} Step {index}." for index in range(62)] + [text]
    documents = http_embedder(url, MODEL_VERSION)(texts)
    validate_vectors(documents, len(texts), DIMENSION)
    np.testing.assert_allclose(documents[0], documents[-1], atol=1e-6)
    raw_vector = np.asarray(raw["embeddings"][0])
    np.testing.assert_allclose(raw_vector / np.linalg.norm(raw_vector), documents[0], atol=1e-6)
    query = json.loads(request("/v1/embed", {"texts": [text], "is_query": True}))
    np.testing.assert_allclose(
        np.asarray(query["embeddings"]), http_embedder(url, MODEL_VERSION)([QUERY_PREFIX + text]), atol=1e-6
    )
    for invalid in ([], ["x"] * 65, ["x" * 2049]):
        with pytest.raises(HTTPError) as error:
            request("/v1/embed", {"texts": invalid})
        assert error.value.code in {400, 422}
    metrics = request("/metrics").decode()
    for name in ("tactical_encoder_requests_total", "tactical_encoder_batch_size_count",
                 "tactical_encoder_inference_seconds_count"):
        assert any(line.startswith(name + " ") for line in metrics.splitlines())
