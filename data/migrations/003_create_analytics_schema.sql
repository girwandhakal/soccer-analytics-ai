CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE IF NOT EXISTS analytics.player_match_stats (
    match_id bigint NOT NULL REFERENCES core.matches (match_id) ON DELETE CASCADE,
    competition_id integer NOT NULL,
    season_id integer NOT NULL,
    team_id integer NOT NULL REFERENCES core.teams (team_id),
    team_name text NOT NULL,
    player_id integer NOT NULL REFERENCES core.players (player_id),
    player_name text NOT NULL,
    stage_name text NOT NULL,
    match_date date NOT NULL,
    role_bucket text,
    minutes_played double precision NOT NULL CHECK (minutes_played >= 0),
    goals integer NOT NULL DEFAULT 0,
    assists integer NOT NULL DEFAULT 0,
    shots integer NOT NULL DEFAULT 0,
    shots_on_target integer NOT NULL DEFAULT 0,
    np_goals integer NOT NULL DEFAULT 0,
    xg double precision NOT NULL DEFAULT 0,
    npxg double precision NOT NULL DEFAULT 0,
    xa double precision NOT NULL DEFAULT 0,
    key_passes integer NOT NULL DEFAULT 0,
    goals_minus_xg double precision NOT NULL DEFAULT 0,
    total_pass_events integer NOT NULL DEFAULT 0,
    passes_completed integer NOT NULL DEFAULT 0,
    pass_attempts integer NOT NULL DEFAULT 0,
    pass_completion_pct double precision,
    progressive_passes integer NOT NULL DEFAULT 0,
    crosses integer NOT NULL DEFAULT 0,
    through_balls integer NOT NULL DEFAULT 0,
    pressures integer NOT NULL DEFAULT 0,
    tackles_interceptions integer NOT NULL DEFAULT 0,
    clearances integer NOT NULL DEFAULT 0,
    blocks integer NOT NULL DEFAULT 0,
    ball_recoveries integer NOT NULL DEFAULT 0,
    yellow_cards integer NOT NULL DEFAULT 0,
    red_cards integer NOT NULL DEFAULT 0,
    PRIMARY KEY (match_id, team_id, player_id)
);

CREATE TABLE IF NOT EXISTS analytics.team_match_stats (
    match_id bigint NOT NULL REFERENCES core.matches (match_id) ON DELETE CASCADE,
    competition_id integer NOT NULL,
    season_id integer NOT NULL,
    team_id integer NOT NULL REFERENCES core.teams (team_id),
    team_name text NOT NULL,
    opponent_team_id integer NOT NULL REFERENCES core.teams (team_id),
    opponent_team_name text NOT NULL,
    side text NOT NULL CHECK (side IN ('home', 'away')),
    stage_name text NOT NULL,
    match_date date NOT NULL,
    goals_for integer NOT NULL DEFAULT 0,
    shot_goals integer NOT NULL DEFAULT 0,
    own_goals_for integer NOT NULL DEFAULT 0,
    goals_against integer NOT NULL DEFAULT 0,
    shots integer NOT NULL DEFAULT 0,
    shots_on_target integer NOT NULL DEFAULT 0,
    xg double precision NOT NULL DEFAULT 0,
    npxg double precision NOT NULL DEFAULT 0,
    goals_minus_xg double precision NOT NULL DEFAULT 0,
    total_pass_events integer NOT NULL DEFAULT 0,
    passes_completed integer NOT NULL DEFAULT 0,
    pass_attempts integer NOT NULL DEFAULT 0,
    pass_completion_pct double precision,
    progressive_passes integer NOT NULL DEFAULT 0,
    key_passes integer NOT NULL DEFAULT 0,
    xa double precision NOT NULL DEFAULT 0,
    possession_events_share double precision,
    pressures integer NOT NULL DEFAULT 0,
    tackles_interceptions integer NOT NULL DEFAULT 0,
    clearances integer NOT NULL DEFAULT 0,
    yellow_cards integer NOT NULL DEFAULT 0,
    red_cards integer NOT NULL DEFAULT 0,
    PRIMARY KEY (match_id, team_id)
);

CREATE TABLE IF NOT EXISTS analytics.player_stats (
    competition_id integer NOT NULL,
    season_id integer NOT NULL,
    team_id integer NOT NULL REFERENCES core.teams (team_id),
    team_name text NOT NULL,
    player_id integer NOT NULL REFERENCES core.players (player_id),
    player_name text NOT NULL,
    role_bucket text,
    matches_played integer NOT NULL DEFAULT 0,
    minutes_played double precision NOT NULL CHECK (minutes_played >= 0),
    goals integer NOT NULL DEFAULT 0,
    assists integer NOT NULL DEFAULT 0,
    shots integer NOT NULL DEFAULT 0,
    shots_on_target integer NOT NULL DEFAULT 0,
    np_goals integer NOT NULL DEFAULT 0,
    xg double precision NOT NULL DEFAULT 0,
    npxg double precision NOT NULL DEFAULT 0,
    xa double precision NOT NULL DEFAULT 0,
    key_passes integer NOT NULL DEFAULT 0,
    goals_minus_xg double precision NOT NULL DEFAULT 0,
    passes_completed integer NOT NULL DEFAULT 0,
    pass_attempts integer NOT NULL DEFAULT 0,
    pass_completion_pct double precision,
    progressive_passes integer NOT NULL DEFAULT 0,
    pressures integer NOT NULL DEFAULT 0,
    tackles_interceptions integer NOT NULL DEFAULT 0,
    yellow_cards integer NOT NULL DEFAULT 0,
    red_cards integer NOT NULL DEFAULT 0,
    goals_per90 double precision,
    assists_per90 double precision,
    shots_per90 double precision,
    xg_per90 double precision,
    npxg_per90 double precision,
    xa_per90 double precision,
    key_passes_per90 double precision,
    progressive_passes_per90 double precision,
    pressures_per90 double precision,
    tackles_interceptions_per90 double precision,
    xg_per90_pct_rank double precision,
    npxg_per90_pct_rank double precision,
    xa_per90_pct_rank double precision,
    progressive_passes_per90_pct_rank double precision,
    tackles_interceptions_per90_pct_rank double precision,
    metric_catalog_version text NOT NULL,
    source_revision text NOT NULL,
    PRIMARY KEY (competition_id, season_id, team_id, player_id)
);

CREATE TABLE IF NOT EXISTS analytics.team_stats (
    competition_id integer NOT NULL,
    season_id integer NOT NULL,
    team_id integer NOT NULL REFERENCES core.teams (team_id),
    team_name text NOT NULL,
    matches_played integer NOT NULL DEFAULT 0,
    wins integer NOT NULL DEFAULT 0,
    draws integer NOT NULL DEFAULT 0,
    losses integer NOT NULL DEFAULT 0,
    goals_for integer NOT NULL DEFAULT 0,
    shot_goals integer NOT NULL DEFAULT 0,
    own_goals_for integer NOT NULL DEFAULT 0,
    goals_against integer NOT NULL DEFAULT 0,
    goal_diff integer NOT NULL DEFAULT 0,
    shots integer NOT NULL DEFAULT 0,
    shots_on_target integer NOT NULL DEFAULT 0,
    xg double precision NOT NULL DEFAULT 0,
    npxg double precision NOT NULL DEFAULT 0,
    goals_minus_xg double precision NOT NULL DEFAULT 0,
    passes_completed integer NOT NULL DEFAULT 0,
    pass_attempts integer NOT NULL DEFAULT 0,
    pass_completion_pct double precision,
    progressive_passes integer NOT NULL DEFAULT 0,
    avg_possession_share double precision,
    pressures integer NOT NULL DEFAULT 0,
    tackles_interceptions integer NOT NULL DEFAULT 0,
    yellow_cards integer NOT NULL DEFAULT 0,
    red_cards integer NOT NULL DEFAULT 0,
    metric_catalog_version text NOT NULL,
    source_revision text NOT NULL,
    PRIMARY KEY (competition_id, season_id, team_id)
);

CREATE OR REPLACE VIEW analytics.v_shots AS
SELECT
    s.event_id,
    s.match_id,
    m.competition_id,
    m.season_id,
    m.stage_name,
    m.match_date,
    s.team_id,
    t.team_name,
    s.player_id,
    pl.player_name,
    s.period,
    e.minute,
    e.second,
    e.location_x,
    e.location_y,
    s.end_location_x,
    s.end_location_y,
    s.end_location_z,
    s.statsbomb_xg,
    s.outcome_name,
    s.shot_type_name,
    s.body_part_name,
    s.technique_name,
    (s.outcome_name = 'Goal') AS is_goal,
    (s.shot_type_name = 'Penalty') AS is_penalty,
    s.first_time,
    s.one_on_one,
    s.open_goal,
    s.key_pass_id
FROM core.shots AS s
JOIN core.events AS e ON e.event_id = s.event_id
JOIN core.matches AS m ON m.match_id = s.match_id
JOIN core.teams AS t ON t.team_id = s.team_id
JOIN core.players AS pl ON pl.player_id = s.player_id;

CREATE OR REPLACE VIEW analytics.v_passes AS
SELECT
    p.event_id,
    p.match_id,
    m.competition_id,
    m.season_id,
    m.stage_name,
    p.team_id,
    t.team_name,
    p.player_id,
    pl.player_name,
    p.recipient_id,
    rec.player_name AS recipient_name,
    p.period,
    e.minute,
    e.second,
    e.location_x,
    e.location_y,
    p.end_location_x,
    p.end_location_y,
    p.length,
    p.angle,
    p.height_name,
    p.pass_type_name,
    p.outcome_name,
    (p.outcome_name IS NULL) AS is_completed,
    (
        p.outcome_name IS NULL
        AND (
            p.pass_type_name IS NULL
            OR p.pass_type_name NOT IN ('Free Kick', 'Corner', 'Throw-in', 'Goal Kick', 'Kick Off')
        )
        AND e.location_x IS NOT NULL
        AND e.location_y IS NOT NULL
        AND (
            sqrt(power(120.0 - p.end_location_x, 2) + power(40.0 - p.end_location_y, 2))
                <= 0.75 * sqrt(power(120.0 - e.location_x, 2) + power(40.0 - e.location_y, 2))
            OR (e.location_x >= 60.0 AND (p.end_location_x - e.location_x) >= 10.0)
        )
    ) AS is_progressive,
    p.shot_assist,
    p.goal_assist,
    p.is_cross,
    p.through_ball,
    p.switch,
    p.assisted_shot_id
FROM core.passes AS p
JOIN core.events AS e ON e.event_id = p.event_id
JOIN core.matches AS m ON m.match_id = p.match_id
JOIN core.teams AS t ON t.team_id = p.team_id
JOIN core.players AS pl ON pl.player_id = p.player_id
LEFT JOIN core.players AS rec ON rec.player_id = p.recipient_id;

CREATE OR REPLACE VIEW analytics.v_match_timeline AS
SELECT
    e.event_id,
    e.match_id,
    e.event_index,
    m.stage_name,
    e.period,
    e.event_timestamp,
    e.minute,
    e.second,
    e.type_id,
    e.type_name,
    e.team_id,
    t.team_name,
    e.player_id,
    pl.player_name,
    e.position_name,
    e.location_x,
    e.location_y,
    e.possession,
    e.card_type,
    e.tactics_formation
FROM core.events AS e
JOIN core.matches AS m ON m.match_id = e.match_id
JOIN core.teams AS t ON t.team_id = e.team_id
LEFT JOIN core.players AS pl ON pl.player_id = e.player_id
ORDER BY e.match_id, e.event_index;

CREATE INDEX IF NOT EXISTS idx_pms_edition ON analytics.player_match_stats (competition_id, season_id);
CREATE INDEX IF NOT EXISTS idx_pms_team ON analytics.player_match_stats (team_id);
CREATE INDEX IF NOT EXISTS idx_pms_player ON analytics.player_match_stats (player_id);
CREATE INDEX IF NOT EXISTS idx_pms_role ON analytics.player_match_stats (role_bucket);

CREATE INDEX IF NOT EXISTS idx_tms_edition ON analytics.team_match_stats (competition_id, season_id);
CREATE INDEX IF NOT EXISTS idx_tms_team ON analytics.team_match_stats (team_id);

CREATE INDEX IF NOT EXISTS idx_ps_team ON analytics.player_stats (team_id);
CREATE INDEX IF NOT EXISTS idx_ps_player ON analytics.player_stats (player_id);
CREATE INDEX IF NOT EXISTS idx_ps_role ON analytics.player_stats (role_bucket);

CREATE INDEX IF NOT EXISTS idx_ts_team ON analytics.team_stats (team_id);
