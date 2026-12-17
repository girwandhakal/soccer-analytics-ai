CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE ai.possession_embeddings (
    possession_uid text PRIMARY KEY,
    competition_id integer NOT NULL,
    season_id integer NOT NULL,
    match_id bigint NOT NULL REFERENCES core.matches (match_id) ON DELETE CASCADE,
    possession_id integer NOT NULL,
    team_id integer NOT NULL,
    team_name text NOT NULL,
    opponent_team_id integer NOT NULL,
    opponent_team_name text NOT NULL,
    stage_name text NOT NULL,
    play_pattern text NOT NULL,
    period integer NOT NULL CHECK (period BETWEEN 1 AND 4),
    start_minute integer NOT NULL,
    start_second integer NOT NULL CHECK (start_second BETWEEN 0 AND 59),
    duration_sec real NOT NULL CHECK (duration_sec >= 0),
    pass_count integer NOT NULL,
    progressive_pass_count integer NOT NULL,
    ended_in_shot boolean NOT NULL,
    ended_in_goal boolean NOT NULL,
    shot_outcome text,
    max_xg real NOT NULL CHECK (max_xg BETWEEN 0 AND 1),
    has_360 boolean NOT NULL,
    involved_player_ids integer[] NOT NULL,
    primary_player_id integer,
    primary_player_name text,
    narrative_text text NOT NULL,
    narrative_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', narrative_text)) STORED,
    event_sequence jsonb NOT NULL CHECK (jsonb_typeof(event_sequence) = 'array'),
    text_embedding vector(384) NOT NULL,
    spatial_vector vector(24) NOT NULL,
    model_version text NOT NULL,
    feature_schema_version text NOT NULL,
    dataset_revision text NOT NULL,
    UNIQUE (match_id, possession_id)
);

CREATE INDEX possession_embeddings_text_hnsw ON ai.possession_embeddings
    USING hnsw (text_embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX possession_embeddings_spatial_hnsw ON ai.possession_embeddings
    USING hnsw (spatial_vector vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX possession_embeddings_narrative_gin ON ai.possession_embeddings USING gin (narrative_tsv);
CREATE INDEX possession_embeddings_players_gin ON ai.possession_embeddings USING gin (involved_player_ids);
CREATE INDEX possession_embeddings_team_filter ON ai.possession_embeddings
    (competition_id, season_id, team_id, ended_in_shot, stage_name);
CREATE INDEX possession_embeddings_stage_filter ON ai.possession_embeddings
    (competition_id, season_id, stage_name, ended_in_goal);

CREATE TABLE ai.sequence_search_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    mode text NOT NULL,
    cache_hit boolean NOT NULL,
    latency_ms real NOT NULL CHECK (latency_ms >= 0),
    model_version text,
    fallback_used boolean NOT NULL
);

REVOKE ALL ON SCHEMA ai FROM PUBLIC, analyst_readonly;
REVOKE ALL ON ALL TABLES IN SCHEMA ai FROM PUBLIC, analyst_readonly;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA ai FROM PUBLIC, analyst_readonly;
