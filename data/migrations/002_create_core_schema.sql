CREATE SCHEMA IF NOT EXISTS core;

CREATE TABLE IF NOT EXISTS core.competition_editions (
    competition_id integer NOT NULL,
    season_id integer NOT NULL,
    competition_name text NOT NULL,
    season_name text NOT NULL,
    country_name text NOT NULL,
    competition_gender text,
    competition_youth boolean,
    competition_international boolean,
    source_revision text NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (competition_id, season_id)
);

CREATE TABLE IF NOT EXISTS core.teams (
    team_id integer PRIMARY KEY,
    team_name text NOT NULL,
    team_gender text,
    country_id integer,
    country_name text
);

CREATE TABLE IF NOT EXISTS core.players (
    player_id integer PRIMARY KEY,
    player_name text NOT NULL,
    player_nickname text,
    country_id integer,
    country_name text
);

CREATE TABLE IF NOT EXISTS core.matches (
    match_id bigint PRIMARY KEY,
    competition_id integer NOT NULL,
    season_id integer NOT NULL,
    stage_id integer NOT NULL,
    stage_name text NOT NULL,
    match_week integer NOT NULL,
    match_date date NOT NULL,
    kick_off time,
    home_team_id integer NOT NULL REFERENCES core.teams (team_id),
    away_team_id integer NOT NULL REFERENCES core.teams (team_id),
    home_score integer NOT NULL CHECK (home_score >= 0),
    away_score integer NOT NULL CHECK (away_score >= 0),
    stadium_id integer,
    stadium_name text,
    stadium_country text,
    referee_id integer,
    referee_name text,
    referee_country text,
    match_status text NOT NULL,
    match_status_360 text,
    data_version text,
    shot_fidelity_version text,
    xy_fidelity_version text,
    last_updated timestamptz,
    last_updated_360 timestamptz,
    source_revision text NOT NULL,
    FOREIGN KEY (competition_id, season_id)
        REFERENCES core.competition_editions (competition_id, season_id),
    CHECK (home_team_id <> away_team_id)
);

CREATE TABLE IF NOT EXISTS core.match_teams (
    match_id bigint NOT NULL REFERENCES core.matches (match_id) ON DELETE CASCADE,
    team_id integer NOT NULL REFERENCES core.teams (team_id),
    side text NOT NULL CHECK (side IN ('home', 'away')),
    team_group text,
    goals_for integer NOT NULL CHECK (goals_for >= 0),
    goals_against integer NOT NULL CHECK (goals_against >= 0),
    managers jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (match_id, team_id),
    UNIQUE (match_id, side)
);

CREATE TABLE IF NOT EXISTS core.lineups (
    match_id bigint NOT NULL REFERENCES core.matches (match_id) ON DELETE CASCADE,
    team_id integer NOT NULL REFERENCES core.teams (team_id),
    player_id integer NOT NULL REFERENCES core.players (player_id),
    jersey_number integer NOT NULL CHECK (jersey_number > 0),
    cards jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (match_id, team_id, player_id),
    FOREIGN KEY (match_id, team_id)
        REFERENCES core.match_teams (match_id, team_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS core.player_intervals (
    match_id bigint NOT NULL REFERENCES core.matches (match_id) ON DELETE CASCADE,
    team_id integer NOT NULL REFERENCES core.teams (team_id),
    player_id integer NOT NULL REFERENCES core.players (player_id),
    interval_index integer NOT NULL CHECK (interval_index >= 0),
    from_period integer NOT NULL CHECK (from_period BETWEEN 1 AND 4),
    to_period integer NOT NULL CHECK (to_period BETWEEN 1 AND 4 AND to_period >= from_period),
    from_second double precision NOT NULL CHECK (from_second >= 0),
    to_second double precision NOT NULL CHECK (to_second >= 0),
    minutes_played double precision NOT NULL CHECK (minutes_played >= 0),
    start_reason text NOT NULL,
    end_reason text NOT NULL,
    derived_from text NOT NULL CHECK (derived_from IN ('events', 'lineup_fallback')),
    PRIMARY KEY (match_id, team_id, player_id, interval_index),
    FOREIGN KEY (match_id, team_id, player_id)
        REFERENCES core.lineups (match_id, team_id, player_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS core.events (
    event_id uuid PRIMARY KEY,
    match_id bigint NOT NULL REFERENCES core.matches (match_id) ON DELETE CASCADE,
    event_index integer NOT NULL CHECK (event_index > 0),
    period integer NOT NULL CHECK (period BETWEEN 1 AND 5),
    event_timestamp interval NOT NULL,
    minute integer NOT NULL CHECK (minute >= 0),
    second integer NOT NULL CHECK (second BETWEEN 0 AND 59),
    duration double precision CHECK (duration IS NULL OR duration >= 0),
    type_id integer NOT NULL,
    type_name text NOT NULL,
    play_pattern_id integer,
    play_pattern_name text,
    possession integer NOT NULL,
    possession_team_id integer NOT NULL REFERENCES core.teams (team_id),
    team_id integer NOT NULL REFERENCES core.teams (team_id),
    player_id integer REFERENCES core.players (player_id),
    position_id integer,
    position_name text,
    location_x double precision CHECK (location_x IS NULL OR (location_x >= 0 AND location_x <= 120)),
    location_y double precision CHECK (location_y IS NULL OR (location_y >= 0 AND location_y <= 80)),
    under_pressure boolean NOT NULL DEFAULT false,
    counterpress boolean NOT NULL DEFAULT false,
    off_camera boolean NOT NULL DEFAULT false,
    is_out boolean NOT NULL DEFAULT false,
    related_events uuid[] NOT NULL DEFAULT '{}',
    card_type text,
    tactics_formation integer,
    substitution_replacement_id integer REFERENCES core.players (player_id),
    substitution_outcome text,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (match_id, event_index)
);

CREATE TABLE IF NOT EXISTS core.shots (
    event_id uuid PRIMARY KEY REFERENCES core.events (event_id) ON DELETE CASCADE,
    match_id bigint NOT NULL REFERENCES core.matches (match_id) ON DELETE CASCADE,
    team_id integer NOT NULL REFERENCES core.teams (team_id),
    player_id integer NOT NULL REFERENCES core.players (player_id),
    period integer NOT NULL CHECK (period BETWEEN 1 AND 5),
    statsbomb_xg double precision NOT NULL CHECK (statsbomb_xg >= 0 AND statsbomb_xg <= 1),
    outcome_id integer NOT NULL,
    outcome_name text NOT NULL,
    shot_type_id integer NOT NULL,
    shot_type_name text NOT NULL,
    body_part_id integer,
    body_part_name text,
    technique_id integer,
    technique_name text,
    end_location_x double precision CHECK (end_location_x IS NULL OR (end_location_x >= 0 AND end_location_x <= 120)),
    end_location_y double precision CHECK (end_location_y IS NULL OR (end_location_y >= 0 AND end_location_y <= 80)),
    end_location_z double precision,
    key_pass_id uuid REFERENCES core.events (event_id),
    first_time boolean NOT NULL DEFAULT false,
    one_on_one boolean NOT NULL DEFAULT false,
    open_goal boolean NOT NULL DEFAULT false,
    deflected boolean NOT NULL DEFAULT false,
    aerial_won boolean NOT NULL DEFAULT false,
    follows_dribble boolean NOT NULL DEFAULT false,
    redirect boolean NOT NULL DEFAULT false,
    saved_off_target boolean NOT NULL DEFAULT false,
    saved_to_post boolean NOT NULL DEFAULT false,
    freeze_frame jsonb
);

CREATE TABLE IF NOT EXISTS core.passes (
    event_id uuid PRIMARY KEY REFERENCES core.events (event_id) ON DELETE CASCADE,
    match_id bigint NOT NULL REFERENCES core.matches (match_id) ON DELETE CASCADE,
    team_id integer NOT NULL REFERENCES core.teams (team_id),
    player_id integer NOT NULL REFERENCES core.players (player_id),
    period integer NOT NULL CHECK (period BETWEEN 1 AND 5),
    recipient_id integer REFERENCES core.players (player_id),
    length double precision NOT NULL CHECK (length >= 0),
    angle double precision NOT NULL,
    height_id integer,
    height_name text,
    pass_type_id integer,
    pass_type_name text,
    body_part_id integer,
    body_part_name text,
    technique_id integer,
    technique_name text,
    outcome_id integer,
    outcome_name text,
    end_location_x double precision NOT NULL CHECK (end_location_x >= 0 AND end_location_x <= 120),
    end_location_y double precision NOT NULL CHECK (end_location_y >= 0 AND end_location_y <= 80),
    assisted_shot_id uuid REFERENCES core.events (event_id),
    shot_assist boolean NOT NULL DEFAULT false,
    goal_assist boolean NOT NULL DEFAULT false,
    is_cross boolean NOT NULL DEFAULT false,
    switch boolean NOT NULL DEFAULT false,
    through_ball boolean NOT NULL DEFAULT false,
    cut_back boolean NOT NULL DEFAULT false,
    aerial_won boolean NOT NULL DEFAULT false,
    deflected boolean NOT NULL DEFAULT false,
    miscommunication boolean NOT NULL DEFAULT false,
    no_touch boolean NOT NULL DEFAULT false,
    inswinging boolean NOT NULL DEFAULT false,
    outswinging boolean NOT NULL DEFAULT false,
    straight boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS core.event_360 (
    event_id uuid PRIMARY KEY REFERENCES core.events (event_id) ON DELETE CASCADE,
    match_id bigint NOT NULL REFERENCES core.matches (match_id) ON DELETE CASCADE,
    visible_area jsonb NOT NULL DEFAULT '[]'::jsonb,
    freeze_frame jsonb NOT NULL DEFAULT '[]'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_matches_edition ON core.matches (competition_id, season_id);
CREATE INDEX IF NOT EXISTS idx_matches_teams ON core.matches (home_team_id, away_team_id);
CREATE INDEX IF NOT EXISTS idx_match_teams_team ON core.match_teams (team_id);
CREATE INDEX IF NOT EXISTS idx_lineups_player ON core.lineups (player_id);
CREATE INDEX IF NOT EXISTS idx_player_intervals_player ON core.player_intervals (player_id);
CREATE INDEX IF NOT EXISTS idx_events_match_team ON core.events (match_id, team_id);
CREATE INDEX IF NOT EXISTS idx_events_player ON core.events (player_id);
CREATE INDEX IF NOT EXISTS idx_events_type_period ON core.events (type_id, period);
CREATE INDEX IF NOT EXISTS idx_shots_match_team ON core.shots (match_id, team_id);
CREATE INDEX IF NOT EXISTS idx_shots_player ON core.shots (player_id);
CREATE INDEX IF NOT EXISTS idx_passes_match_team ON core.passes (match_id, team_id);
CREATE INDEX IF NOT EXISTS idx_passes_player ON core.passes (player_id);
CREATE INDEX IF NOT EXISTS idx_passes_recipient ON core.passes (recipient_id);
CREATE INDEX IF NOT EXISTS idx_event_360_match ON core.event_360 (match_id);
