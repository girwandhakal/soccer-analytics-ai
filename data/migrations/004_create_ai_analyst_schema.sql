CREATE SCHEMA IF NOT EXISTS ai;

CREATE TABLE IF NOT EXISTS ai.conversations (
    conversation_id uuid PRIMARY KEY,
    competition_id integer NOT NULL DEFAULT 43,
    season_id integer NOT NULL DEFAULT 106,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ai.conversation_turns (
    turn_id uuid PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES ai.conversations (conversation_id) ON DELETE CASCADE,
    turn_index integer NOT NULL CHECK (turn_index > 0),
    user_message text NOT NULL,
    status text NOT NULL CHECK (status IN ('answered', 'clarification', 'unanswerable', 'error')),
    resolved_entities jsonb NOT NULL DEFAULT '{}'::jsonb,
    effective_filters jsonb NOT NULL DEFAULT '{}'::jsonb,
    generated_sql text,
    result_rows jsonb,
    answer_markdown text NOT NULL,
    error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (conversation_id, turn_index)
);

CREATE INDEX IF NOT EXISTS idx_ai_turns_conversation
    ON ai.conversation_turns (conversation_id, turn_index);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analyst_readonly') THEN
        CREATE ROLE analyst_readonly NOLOGIN;
    END IF;
    EXECUTE format('GRANT analyst_readonly TO %I', current_user);
END $$;

REVOKE ALL ON SCHEMA raw, core, ai FROM analyst_readonly;
REVOKE ALL ON ALL TABLES IN SCHEMA raw, core, ai FROM analyst_readonly;

GRANT USAGE ON SCHEMA analytics TO analyst_readonly;
REVOKE ALL ON ALL TABLES IN SCHEMA analytics FROM analyst_readonly;
GRANT SELECT ON
    analytics.player_match_stats,
    analytics.team_match_stats,
    analytics.player_stats,
    analytics.team_stats,
    analytics.v_shots,
    analytics.v_passes,
    analytics.v_match_timeline
TO analyst_readonly;
