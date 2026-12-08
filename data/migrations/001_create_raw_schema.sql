CREATE SCHEMA IF NOT EXISTS raw;

CREATE TABLE IF NOT EXISTS raw.ingestion_batches (
    batch_id uuid PRIMARY KEY,
    competition_id integer NOT NULL,
    season_id integer NOT NULL,
    source_revision text NOT NULL,
    manifest jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE TABLE IF NOT EXISTS raw.matches (
    match_id bigint NOT NULL,
    source_revision text NOT NULL,
    batch_id uuid NOT NULL REFERENCES raw.ingestion_batches (batch_id),
    competition_id integer NOT NULL,
    season_id integer NOT NULL,
    file_path text NOT NULL,
    payload_sha256 text NOT NULL,
    payload jsonb NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (match_id, source_revision)
);

CREATE TABLE IF NOT EXISTS raw.events (
    match_id bigint NOT NULL,
    source_revision text NOT NULL,
    batch_id uuid NOT NULL REFERENCES raw.ingestion_batches (batch_id),
    file_path text NOT NULL,
    payload_sha256 text NOT NULL,
    payload jsonb NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (match_id, source_revision)
);

CREATE TABLE IF NOT EXISTS raw.lineups (
    match_id bigint NOT NULL,
    source_revision text NOT NULL,
    batch_id uuid NOT NULL REFERENCES raw.ingestion_batches (batch_id),
    file_path text NOT NULL,
    payload_sha256 text NOT NULL,
    payload jsonb NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (match_id, source_revision)
);

CREATE TABLE IF NOT EXISTS raw.three_sixty (
    match_id bigint NOT NULL,
    source_revision text NOT NULL,
    batch_id uuid NOT NULL REFERENCES raw.ingestion_batches (batch_id),
    file_path text NOT NULL,
    payload_sha256 text NOT NULL,
    payload jsonb NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (match_id, source_revision)
);
