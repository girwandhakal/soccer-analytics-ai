"""Normalize raw StatsBomb 2022 World Cup JSON payloads into PostgreSQL core tables."""

from collections import defaultdict
from dataclasses import dataclass
import json
import sys
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from data.ingestion.db import resolve_dsn
from data.ingestion.migrate import DEFAULT_MIGRATIONS_DIR, apply_migrations


SUBTYPE_PAYLOAD_KEYS: tuple[str, ...] = (
    "50_50",
    "bad_behaviour",
    "ball_receipt",
    "ball_recovery",
    "block",
    "carry",
    "clearance",
    "dribble",
    "duel",
    "foul_committed",
    "foul_won",
    "goalkeeper",
    "half_start",
    "injury_stoppage",
    "interception",
    "miscontrol",
    "tactics",
)

RED_CARD_NAMES = frozenset({"Red Card", "Second Yellow"})

SHOT_FLAGS: tuple[str, ...] = (
    "first_time",
    "one_on_one",
    "open_goal",
    "deflected",
    "aerial_won",
    "follows_dribble",
    "redirect",
    "saved_off_target",
    "saved_to_post",
)

PASS_FLAGS: tuple[str, ...] = (
    "shot_assist",
    "goal_assist",
    "cross",
    "switch",
    "through_ball",
    "cut_back",
    "aerial_won",
    "deflected",
    "miscommunication",
    "no_touch",
    "inswinging",
    "outswinging",
    "straight",
)


@dataclass(frozen=True)
class CoreDataset:
    source_revision: str
    competition_editions: list[tuple[Any, ...]]
    teams: list[tuple[Any, ...]]
    players: list[tuple[Any, ...]]
    matches: list[tuple[Any, ...]]
    match_teams: list[tuple[Any, ...]]
    lineups: list[tuple[Any, ...]]
    player_intervals: list[tuple[Any, ...]]
    events: list[tuple[Any, ...]]
    shots: list[tuple[Any, ...]]
    passes: list[tuple[Any, ...]]
    event_360: list[tuple[Any, ...]]
    lineup_card_count: int
    event_card_count: int
    match_goal_total: int
    event_goal_total: int


@dataclass(frozen=True)
class CoreLoadSummary:
    source_revision: str
    matches_loaded: int
    teams_loaded: int
    players_loaded: int
    lineups_loaded: int
    player_intervals_loaded: int
    events_loaded: int
    shots_loaded: int
    passes_loaded: int
    event_360_loaded: int


def parse_timestamp_seconds(timestamp: str) -> float:
    """Convert HH:MM:SS(.mmm) period clock string into seconds."""
    hours, minutes, seconds = timestamp.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _extract_card_type(event: dict[str, Any]) -> str | None:
    for parent_key in ("foul_committed", "bad_behaviour"):
        card = (event.get(parent_key) or {}).get("card")
        if isinstance(card, dict) and card.get("name"):
            return str(card["name"])
    return None


def _compute_interval_minutes(
    from_period: int,
    from_second: float,
    to_period: int,
    to_second: float,
    period_ends: dict[int, float],
) -> float:
    if to_period < from_period:
        return 0.0
    if from_period == to_period:
        return max(0.0, (to_second - from_second) / 60.0)
    elapsed = max(0.0, period_ends.get(from_period, from_second) - from_second)
    for period in range(from_period + 1, to_period):
        elapsed += period_ends.get(period, 0.0)
    elapsed += max(0.0, to_second)
    return elapsed / 60.0


def derive_match_player_intervals(
    match_id: int,
    match_events: list[dict[str, Any]],
    lineup_entries: list[dict[str, Any]],
) -> list[tuple[Any, ...]]:
    """Derive on-pitch player intervals from match events and period boundaries."""
    ordered = sorted(match_events, key=lambda e: e["index"])
    period_ends: dict[int, float] = {}
    for event in ordered:
        period = event["period"]
        if period > 4:
            continue
        ts_sec = parse_timestamp_seconds(event["timestamp"])
        period_ends[period] = max(period_ends.get(period, 0.0), ts_sec)

    max_reg_period = max(period_ends, default=2)
    roster_keys = {
        (team_entry["team_id"], player_entry["player_id"])
        for team_entry in lineup_entries
        for player_entry in team_entry.get("lineup", [])
    }

    active: dict[tuple[int, int], tuple[int, float, str]] = {}
    closed: dict[tuple[int, int], list[tuple[int, int, float, float, str, str]]] = defaultdict(list)

    def _open(key: tuple[int, int], period: int, sec: float, reason: str) -> None:
        if key in roster_keys and key not in active:
            active[key] = (period, sec, reason)

    def _close(key: tuple[int, int], period: int, sec: float, reason: str) -> None:
        opened = active.pop(key, None)
        if opened is not None:
            from_p, from_s, start_reason = opened
            closed[key].append((from_p, period, from_s, sec, start_reason, reason))

    for event in ordered:
        period = event["period"]
        if period > 4:
            continue
        type_id = event["type"]["id"]
        team_id = event["team"]["id"]
        ts_sec = parse_timestamp_seconds(event["timestamp"])

        if type_id == 35:  # Starting XI
            for starter in (event.get("tactics") or {}).get("lineup", []):
                _open((team_id, starter["player"]["id"]), period, 0.0, "Starting XI")
        elif type_id == 19:  # Substitution
            out_player = (event.get("player") or {}).get("id")
            in_player = ((event.get("substitution") or {}).get("replacement") or {}).get("id")
            if out_player is not None:
                _close((team_id, out_player), period, ts_sec, "Substitution - Off")
            if in_player is not None:
                _open((team_id, in_player), period, ts_sec, "Substitution - On")
        elif type_id == 27:  # Player Off
            player_id = (event.get("player") or {}).get("id")
            if player_id is not None:
                _close((team_id, player_id), period, ts_sec, "Player Off")
        elif type_id == 26:  # Player On
            player_id = (event.get("player") or {}).get("id")
            if player_id is not None:
                _open((team_id, player_id), period, ts_sec, "Player On")

        card_type = _extract_card_type(event)
        if card_type in RED_CARD_NAMES:
            player_id = (event.get("player") or {}).get("id")
            if player_id is not None:
                _close((team_id, player_id), period, ts_sec, card_type)

    final_sec = period_ends.get(max_reg_period, 0.0)
    for key in list(active):
        _close(key, max_reg_period, final_sec, "Final Whistle")

    rows: list[tuple[Any, ...]] = []
    for (team_id, player_id), intervals in sorted(closed.items()):
        for idx, (from_p, to_p, from_s, to_s, start_r, end_r) in enumerate(intervals):
            minutes = _compute_interval_minutes(from_p, from_s, to_p, to_s, period_ends)
            rows.append(
                (
                    match_id,
                    team_id,
                    player_id,
                    idx,
                    from_p,
                    to_p,
                    from_s,
                    to_s,
                    minutes,
                    start_r,
                    end_r,
                    "events",
                )
            )
    return rows


def _id_name(obj: dict[str, Any] | None, id_key: str = "id", name_key: str = "name") -> tuple[int | None, str | None]:
    if not isinstance(obj, dict):
        return None, None
    return obj.get(id_key), obj.get(name_key)


def _xy(coords: list[float] | None) -> tuple[float | None, float | None]:
    if not coords or len(coords) < 2:
        return None, None
    return float(coords[0]), float(coords[1])


def _xyz(coords: list[float] | None) -> tuple[float | None, float | None, float | None]:
    if not coords or len(coords) < 2:
        return None, None, None
    z = float(coords[2]) if len(coords) >= 3 else None
    return float(coords[0]), float(coords[1]), z


def _ensure_player(
    players: dict[int, dict[str, Any]],
    player_id: int | None,
    player_name: str | None,
) -> None:
    if player_id is not None and player_id not in players:
        players[player_id] = {
            "player_id": player_id,
            "player_name": player_name or "",
            "player_nickname": None,
            "country_id": None,
            "country_name": None,
        }


def _extract_shot_row(
    event_id: str,
    match_id: int,
    team_id: int,
    player_id: int,
    period: int,
    shot: dict[str, Any],
) -> tuple[tuple[Any, ...], bool]:
    out_id, out_name = _id_name(shot.get("outcome"))
    stype_id, stype_name = _id_name(shot.get("type"))
    bp_id, bp_name = _id_name(shot.get("body_part"))
    tech_id, tech_name = _id_name(shot.get("technique"))
    end_x, end_y, end_z = _xyz(shot.get("end_location"))
    freeze = shot.get("freeze_frame")
    is_reg_goal = period < 5 and out_name == "Goal"
    row = (
        event_id,
        match_id,
        team_id,
        player_id,
        period,
        float(shot["statsbomb_xg"]),
        out_id,
        out_name,
        stype_id,
        stype_name,
        bp_id,
        bp_name,
        tech_id,
        tech_name,
        end_x,
        end_y,
        end_z,
        shot.get("key_pass_id"),
        *(bool(shot.get(flag, False)) for flag in SHOT_FLAGS),
        Jsonb(freeze) if freeze is not None else None,
    )
    return row, is_reg_goal


def _extract_pass_row(
    event_id: str,
    match_id: int,
    team_id: int,
    player_id: int,
    period: int,
    p: dict[str, Any],
) -> tuple[Any, ...]:
    rec_id, _ = _id_name(p.get("recipient"))
    h_id, h_name = _id_name(p.get("height"))
    pt_id, pt_name = _id_name(p.get("type"))
    bp_id, bp_name = _id_name(p.get("body_part"))
    tech_id, tech_name = _id_name(p.get("technique"))
    out_id, out_name = _id_name(p.get("outcome"))
    end_x, end_y = _xy(p.get("end_location"))
    return (
        event_id,
        match_id,
        team_id,
        player_id,
        period,
        rec_id,
        float(p["length"]),
        float(p["angle"]),
        h_id,
        h_name,
        pt_id,
        pt_name,
        bp_id,
        bp_name,
        tech_id,
        tech_name,
        out_id,
        out_name,
        end_x,
        end_y,
        p.get("assisted_shot_id"),
        *(bool(p.get(flag, False)) for flag in PASS_FLAGS),
    )


def _extract_event_row(
    event: dict[str, Any],
    match_id: int,
    players: dict[int, dict[str, Any]],
) -> tuple[tuple[Any, ...], int | None, str | None]:
    pp_id, pp_name = _id_name(event.get("play_pattern"))
    pos_id, pos_name = _id_name(event.get("position"))
    player_id, player_name = _id_name(event.get("player"))
    _ensure_player(players, player_id, player_name)

    loc_x, loc_y = _xy(event.get("location"))
    card_type = _extract_card_type(event)
    tactics_formation = (event.get("tactics") or {}).get("formation")
    sub = event.get("substitution") or {}
    rep_id, rep_name = _id_name(sub.get("replacement"))
    _ensure_player(players, rep_id, rep_name)
    _, sub_outcome = _id_name(sub.get("outcome"))

    payload = {k: event[k] for k in SUBTYPE_PAYLOAD_KEYS if k in event}
    row = (
        event["id"],
        match_id,
        event["index"],
        event["period"],
        event["timestamp"],
        event["minute"],
        event["second"],
        event.get("duration"),
        event["type"]["id"],
        event["type"]["name"],
        pp_id,
        pp_name,
        event["possession"],
        event["possession_team"]["id"],
        event["team"]["id"],
        player_id,
        pos_id,
        pos_name,
        loc_x,
        loc_y,
        bool(event.get("under_pressure", False)),
        bool(event.get("counterpress", False)),
        bool(event.get("off_camera", False)),
        bool(event.get("out", False)),
        event.get("related_events") or [],
        card_type,
        tactics_formation,
        rep_id,
        sub_outcome,
        Jsonb(payload),
    )
    return row, player_id, card_type


def normalize_snapshot(
    raw_matches: list[tuple[int, dict[str, Any]]],
    raw_events: list[tuple[int, list[dict[str, Any]]]],
    raw_lineups: list[tuple[int, list[dict[str, Any]]]],
    raw_three_sixty: list[tuple[int, list[dict[str, Any]]]],
    source_revision: str,
) -> CoreDataset:
    """Normalize raw JSON payloads into typed tuples for all 11 core tables."""
    editions: dict[tuple[int, int], tuple[Any, ...]] = {}
    teams: dict[int, tuple[Any, ...]] = {}
    players: dict[int, dict[str, Any]] = {}
    matches_out: list[tuple[Any, ...]] = []
    match_teams_out: list[tuple[Any, ...]] = []
    lineups_out: list[tuple[Any, ...]] = []
    intervals_out: list[tuple[Any, ...]] = []
    events_out: list[tuple[Any, ...]] = []
    shots_out: list[tuple[Any, ...]] = []
    passes_out: list[tuple[Any, ...]] = []
    frames_out: list[tuple[Any, ...]] = []

    events_by_match = dict(raw_events)
    lineups_by_match = dict(raw_lineups)
    three_sixty_by_match = dict(raw_three_sixty)

    lineup_card_count = 0
    event_card_count = 0
    match_goal_total = 0
    event_goal_total = 0

    for match_id, match in sorted(raw_matches, key=lambda item: item[0]):
        comp = match["competition"]
        season = match["season"]
        comp_id = comp["competition_id"]
        season_id = season["season_id"]
        editions.setdefault(
            (comp_id, season_id),
            (
                comp_id,
                season_id,
                comp["competition_name"],
                season["season_name"],
                comp["country_name"],
                comp.get("competition_gender"),
                comp.get("competition_youth"),
                comp.get("competition_international"),
                source_revision,
            ),
        )

        home = match["home_team"]
        away = match["away_team"]
        home_id = home["home_team_id"]
        away_id = away["away_team_id"]
        for side_prefix, team_obj in (("home_team", home), ("away_team", away)):
            tid = team_obj[f"{side_prefix}_id"]
            country_id, country_name = _id_name(team_obj.get("country"))
            teams.setdefault(
                tid,
                (
                    tid,
                    team_obj[f"{side_prefix}_name"],
                    team_obj.get(f"{side_prefix}_gender"),
                    country_id,
                    country_name,
                ),
            )

        stage_id, stage_name = _id_name(match.get("competition_stage"))
        stadium = match.get("stadium") or {}
        referee = match.get("referee") or {}
        meta = match.get("metadata") or {}
        home_score = match["home_score"]
        away_score = match["away_score"]
        match_goal_total += home_score + away_score

        matches_out.append(
            (
                match_id,
                comp_id,
                season_id,
                stage_id,
                stage_name,
                match["match_week"],
                match["match_date"],
                match.get("kick_off"),
                home_id,
                away_id,
                home_score,
                away_score,
                stadium.get("id"),
                stadium.get("name"),
                (stadium.get("country") or {}).get("name"),
                referee.get("id"),
                referee.get("name"),
                (referee.get("country") or {}).get("name"),
                match["match_status"],
                match.get("match_status_360"),
                meta.get("data_version"),
                meta.get("shot_fidelity_version"),
                meta.get("xy_fidelity_version"),
                match.get("last_updated"),
                match.get("last_updated_360"),
                source_revision,
            )
        )

        match_teams_out.append(
            (
                match_id,
                home_id,
                "home",
                home.get("home_team_group"),
                home_score,
                away_score,
                Jsonb(home.get("managers") or []),
            )
        )
        match_teams_out.append(
            (
                match_id,
                away_id,
                "away",
                away.get("away_team_group"),
                away_score,
                home_score,
                Jsonb(away.get("managers") or []),
            )
        )

        match_lineups = lineups_by_match.get(match_id, [])
        for team_sheet in match_lineups:
            tid = team_sheet["team_id"]
            for entry in team_sheet.get("lineup", []):
                pid = entry["player_id"]
                c_id, c_name = _id_name(entry.get("country"))
                existing = players.get(pid)
                if existing is None:
                    players[pid] = {
                        "player_id": pid,
                        "player_name": entry["player_name"],
                        "player_nickname": entry.get("player_nickname"),
                        "country_id": c_id,
                        "country_name": c_name,
                    }
                elif existing["player_nickname"] is None and entry.get("player_nickname"):
                    existing["player_nickname"] = entry.get("player_nickname")

                cards = entry.get("cards") or []
                lineup_card_count += len(cards)
                lineups_out.append(
                    (match_id, tid, pid, entry["jersey_number"], Jsonb(cards))
                )

        match_events = events_by_match.get(match_id, [])
        intervals_out.extend(derive_match_player_intervals(match_id, match_events, match_lineups))

        for event in sorted(match_events, key=lambda e: e["index"]):
            event_id = event["id"]
            period = event["period"]
            type_id = event["type"]["id"]
            event_row, player_id, card_type = _extract_event_row(event, match_id, players)
            events_out.append(event_row)
            if card_type is not None:
                event_card_count += 1
            if type_id == 25 and period < 5:  # Own Goal For
                event_goal_total += 1

            shot = event.get("shot")
            if isinstance(shot, dict) and player_id is not None:
                shot_row, is_reg_goal = _extract_shot_row(
                    event_id, match_id, event["team"]["id"], player_id, period, shot
                )
                shots_out.append(shot_row)
                if is_reg_goal:
                    event_goal_total += 1

            p = event.get("pass")
            if isinstance(p, dict) and player_id is not None:
                passes_out.append(
                    _extract_pass_row(
                        event_id, match_id, event["team"]["id"], player_id, period, p
                    )
                )

        for frame in three_sixty_by_match.get(match_id, []):
            frames_out.append(
                (
                    frame["event_uuid"],
                    match_id,
                    Jsonb(frame.get("visible_area") or []),
                    Jsonb(frame.get("freeze_frame") or []),
                )
            )

    players_out = [
        (
            p["player_id"],
            p["player_name"],
            p["player_nickname"],
            p["country_id"],
            p["country_name"],
        )
        for p in sorted(players.values(), key=lambda item: item["player_id"])
    ]

    return CoreDataset(
        source_revision=source_revision,
        competition_editions=list(editions.values()),
        teams=[teams[k] for k in sorted(teams)],
        players=players_out,
        matches=matches_out,
        match_teams=match_teams_out,
        lineups=lineups_out,
        player_intervals=intervals_out,
        events=events_out,
        shots=shots_out,
        passes=passes_out,
        event_360=frames_out,
        lineup_card_count=lineup_card_count,
        event_card_count=event_card_count,
        match_goal_total=match_goal_total,
        event_goal_total=event_goal_total,
    )


def validate_core_dataset(dataset: CoreDataset) -> None:
    """Enforce pre-commit parity and referential invariants on normalized data."""
    if len(dataset.match_teams) != 2 * len(dataset.matches):
        raise ValueError(
            f"Expected {2 * len(dataset.matches)} match_teams rows, found {len(dataset.match_teams)}."
        )
    if dataset.match_goal_total != dataset.event_goal_total:
        raise ValueError(
            f"Goal parity mismatch: match scores={dataset.match_goal_total}, "
            f"events={dataset.event_goal_total}."
        )
    if dataset.lineup_card_count != dataset.event_card_count:
        raise ValueError(
            f"Card parity mismatch: lineups={dataset.lineup_card_count}, "
            f"events={dataset.event_card_count}."
        )
    event_ids = {row[0] for row in dataset.events}
    if len(event_ids) != len(dataset.events):
        raise ValueError("Duplicate event_id detected in normalized events.")
    orphan_360 = {row[0] for row in dataset.event_360} - event_ids
    if orphan_360:
        raise ValueError(f"Found {len(orphan_360)} event_360 rows without matching event_id.")


def _resolve_source_revision(conn: psycopg.Connection, source_revision: str | None) -> str:
    if source_revision:
        return source_revision
    row = conn.execute(
        """
        SELECT source_revision
        FROM raw.ingestion_batches
        WHERE status = 'completed'
        ORDER BY completed_at DESC NULLS LAST, started_at DESC
        LIMIT 1;
        """
    ).fetchone()
    if row is None:
        raise ValueError("No completed batch found in raw.ingestion_batches.")
    return str(row[0])


def _copy_rows(cur: psycopg.Cursor[Any], copy_sql: str, rows: list[tuple[Any, ...]]) -> None:
    if not rows:
        return
    with cur.copy(copy_sql) as copy:
        for row in rows:
            copy.write_row(row)


def _insert_core_dataset(conn: psycopg.Connection, dataset: CoreDataset) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            TRUNCATE
                core.event_360,
                core.passes,
                core.shots,
                core.events,
                core.player_intervals,
                core.lineups,
                core.match_teams,
                core.matches,
                core.players,
                core.teams,
                core.competition_editions
            CASCADE;
            """
        )

        cur.executemany(
            """
            INSERT INTO core.competition_editions (
                competition_id, season_id, competition_name, season_name,
                country_name, competition_gender, competition_youth,
                competition_international, source_revision
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
            """,
            dataset.competition_editions,
        )
        cur.executemany(
            """
            INSERT INTO core.teams (team_id, team_name, team_gender, country_id, country_name)
            VALUES (%s, %s, %s, %s, %s);
            """,
            dataset.teams,
        )
        cur.executemany(
            """
            INSERT INTO core.players (player_id, player_name, player_nickname, country_id, country_name)
            VALUES (%s, %s, %s, %s, %s);
            """,
            dataset.players,
        )
        cur.executemany(
            """
            INSERT INTO core.matches (
                match_id, competition_id, season_id, stage_id, stage_name, match_week,
                match_date, kick_off, home_team_id, away_team_id, home_score, away_score,
                stadium_id, stadium_name, stadium_country, referee_id, referee_name,
                referee_country, match_status, match_status_360, data_version,
                shot_fidelity_version, xy_fidelity_version, last_updated,
                last_updated_360, source_revision
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            );
            """,
            dataset.matches,
        )
        cur.executemany(
            """
            INSERT INTO core.match_teams (
                match_id, team_id, side, team_group, goals_for, goals_against, managers
            ) VALUES (%s, %s, %s, %s, %s, %s, %s);
            """,
            dataset.match_teams,
        )
        _copy_rows(
            cur,
            "COPY core.lineups (match_id, team_id, player_id, jersey_number, cards) FROM STDIN",
            dataset.lineups,
        )
        _copy_rows(
            cur,
            """
            COPY core.player_intervals (
                match_id, team_id, player_id, interval_index, from_period, to_period,
                from_second, to_second, minutes_played, start_reason, end_reason, derived_from
            ) FROM STDIN
            """,
            dataset.player_intervals,
        )
        _copy_rows(
            cur,
            """
            COPY core.events (
                event_id, match_id, event_index, period, event_timestamp, minute, second,
                duration, type_id, type_name, play_pattern_id, play_pattern_name,
                possession, possession_team_id, team_id, player_id, position_id, position_name,
                location_x, location_y, under_pressure, counterpress, off_camera, is_out,
                related_events, card_type, tactics_formation, substitution_replacement_id,
                substitution_outcome, payload
            ) FROM STDIN
            """,
            dataset.events,
        )
        _copy_rows(
            cur,
            """
            COPY core.shots (
                event_id, match_id, team_id, player_id, period, statsbomb_xg,
                outcome_id, outcome_name, shot_type_id, shot_type_name,
                body_part_id, body_part_name, technique_id, technique_name,
                end_location_x, end_location_y, end_location_z, key_pass_id,
                first_time, one_on_one, open_goal, deflected, aerial_won,
                follows_dribble, redirect, saved_off_target, saved_to_post, freeze_frame
            ) FROM STDIN
            """,
            dataset.shots,
        )
        _copy_rows(
            cur,
            """
            COPY core.passes (
                event_id, match_id, team_id, player_id, period, recipient_id,
                length, angle, height_id, height_name, pass_type_id, pass_type_name,
                body_part_id, body_part_name, technique_id, technique_name,
                outcome_id, outcome_name, end_location_x, end_location_y,
                assisted_shot_id, shot_assist, goal_assist, is_cross, switch,
                through_ball, cut_back, aerial_won, deflected, miscommunication,
                no_touch, inswinging, outswinging, straight
            ) FROM STDIN
            """,
            dataset.passes,
        )
        _copy_rows(
            cur,
            "COPY core.event_360 (event_id, match_id, visible_area, freeze_frame) FROM STDIN",
            dataset.event_360,
        )


def load_core_snapshot(
    dsn: str,
    source_revision: str | None = None,
    apply_schema: bool = True,
) -> CoreLoadSummary:
    """Normalize raw.* payloads for a source_revision and load core.* atomically."""
    if apply_schema:
        apply_migrations(dsn, DEFAULT_MIGRATIONS_DIR)

    with psycopg.connect(dsn) as conn:
        revision = _resolve_source_revision(conn, source_revision)
        raw_matches = conn.execute(
            "SELECT match_id, payload FROM raw.matches WHERE source_revision = %s;",
            (revision,),
        ).fetchall()
        if not raw_matches:
            raise ValueError(f"No raw.matches rows found for source_revision={revision!r}.")

        raw_events = conn.execute(
            "SELECT match_id, payload FROM raw.events WHERE source_revision = %s;",
            (revision,),
        ).fetchall()
        raw_lineups = conn.execute(
            "SELECT match_id, payload FROM raw.lineups WHERE source_revision = %s;",
            (revision,),
        ).fetchall()
        raw_three_sixty = conn.execute(
            "SELECT match_id, payload FROM raw.three_sixty WHERE source_revision = %s;",
            (revision,),
        ).fetchall()

        dataset = normalize_snapshot(
            raw_matches=raw_matches,
            raw_events=raw_events,
            raw_lineups=raw_lineups,
            raw_three_sixty=raw_three_sixty,
            source_revision=revision,
        )
        validate_core_dataset(dataset)
        _insert_core_dataset(conn, dataset)
        conn.commit()

    return CoreLoadSummary(
        source_revision=revision,
        matches_loaded=len(dataset.matches),
        teams_loaded=len(dataset.teams),
        players_loaded=len(dataset.players),
        lineups_loaded=len(dataset.lineups),
        player_intervals_loaded=len(dataset.player_intervals),
        events_loaded=len(dataset.events),
        shots_loaded=len(dataset.shots),
        passes_loaded=len(dataset.passes),
        event_360_loaded=len(dataset.event_360),
    )


def main() -> int:
    try:
        dsn = resolve_dsn()
        summary = load_core_snapshot(dsn=dsn)
    except (OSError, ValueError, psycopg.Error) as error:
        print(f"Core load failed: {error}", file=sys.stderr)
        return 1

    print(json.dumps(summary.__dict__, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
