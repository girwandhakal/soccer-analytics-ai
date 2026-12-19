"""Unit and PostgreSQL parity tests for core schema normalization and loading."""

import unittest

import psycopg
import pytest

from data.ingestion.db import resolve_dsn
from data.ingestion.load_core import (
    derive_match_player_intervals,
    normalize_snapshot,
    parse_timestamp_seconds,
    validate_core_dataset,
)
from data.ingestion.migrate import apply_migrations


def _has_populated_core_db() -> bool:
    try:
        dsn = resolve_dsn()
        with psycopg.connect(dsn) as conn:
            row = conn.execute("SELECT count(*) FROM core.matches;").fetchone()
            return row is not None and row[0] == 64
    except Exception:
        return False


def _synthetic_raw_inputs() -> tuple[list, list, list, list]:
    matches = [
        (
            1001,
            {
                "match_id": 1001,
                "competition": {
                    "competition_id": 43,
                    "competition_name": "FIFA World Cup",
                    "country_name": "International",
                },
                "season": {"season_id": 106, "season_name": "2022"},
                "competition_stage": {"id": 26, "name": "Final"},
                "match_week": 7,
                "match_date": "2022-12-18",
                "kick_off": "16:00:00",
                "home_team": {
                    "home_team_id": 1,
                    "home_team_name": "Argentina",
                    "home_team_gender": "male",
                    "country": {"id": 11, "name": "Argentina"},
                    "managers": [],
                },
                "away_team": {
                    "away_team_id": 2,
                    "away_team_name": "France",
                    "away_team_gender": "male",
                    "country": {"id": 78, "name": "France"},
                    "managers": [],
                },
                "home_score": 1,
                "away_score": 0,
                "match_status": "available",
                "match_status_360": "available",
            },
        )
    ]
    lineups = [
        (
            1001,
            [
                {
                    "team_id": 1,
                    "team_name": "Argentina",
                    "lineup": [
                        {
                            "player_id": 10,
                            "player_name": "Lionel Messi",
                            "player_nickname": None,
                            "jersey_number": 10,
                            "country": {"id": 11, "name": "Argentina"},
                            "cards": [],
                        },
                        {
                            "player_id": 11,
                            "player_name": "Angel Di Maria",
                            "player_nickname": None,
                            "jersey_number": 11,
                            "country": {"id": 11, "name": "Argentina"},
                            "cards": [],
                        },
                    ],
                },
                {
                    "team_id": 2,
                    "team_name": "France",
                    "lineup": [
                        {
                            "player_id": 20,
                            "player_name": "Kylian Mbappe",
                            "player_nickname": None,
                            "jersey_number": 10,
                            "country": {"id": 78, "name": "France"},
                            "cards": [
                                {
                                    "card_type": "Red Card",
                                    "period": 2,
                                    "reason": "Foul Committed",
                                    "time": "75:00",
                                }
                            ],
                        }
                    ],
                },
            ],
        )
    ]
    events = [
        (
            1001,
            [
                {
                    "id": "00000000-0000-0000-0000-000000000001",
                    "index": 1,
                    "period": 1,
                    "timestamp": "00:00:00.000",
                    "minute": 0,
                    "second": 0,
                    "type": {"id": 35, "name": "Starting XI"},
                    "possession": 1,
                    "possession_team": {"id": 1, "name": "Argentina"},
                    "team": {"id": 1, "name": "Argentina"},
                    "tactics": {
                        "formation": 433,
                        "lineup": [{"player": {"id": 10, "name": "Lionel Messi"}}],
                    },
                },
                {
                    "id": "00000000-0000-0000-0000-000000000002",
                    "index": 2,
                    "period": 1,
                    "timestamp": "00:00:00.000",
                    "minute": 0,
                    "second": 0,
                    "type": {"id": 35, "name": "Starting XI"},
                    "possession": 1,
                    "possession_team": {"id": 1, "name": "Argentina"},
                    "team": {"id": 2, "name": "France"},
                    "tactics": {
                        "formation": 4231,
                        "lineup": [{"player": {"id": 20, "name": "Kylian Mbappe"}}],
                    },
                },
                {
                    "id": "00000000-0000-0000-0000-000000000003",
                    "index": 3,
                    "period": 1,
                    "timestamp": "00:10:00.000",
                    "minute": 10,
                    "second": 0,
                    "type": {"id": 30, "name": "Pass"},
                    "possession": 2,
                    "possession_team": {"id": 1, "name": "Argentina"},
                    "team": {"id": 1, "name": "Argentina"},
                    "player": {"id": 10, "name": "Lionel Messi"},
                    "location": [60.0, 40.0],
                    "pass": {
                        "length": 15.0,
                        "angle": 0.2,
                        "end_location": [75.0, 42.0],
                        "recipient": {"id": 11, "name": "Angel Di Maria"},
                        "goal_assist": True,
                    },
                },
                {
                    "id": "00000000-0000-0000-0000-000000000004",
                    "index": 4,
                    "period": 1,
                    "timestamp": "00:20:00.000",
                    "minute": 20,
                    "second": 0,
                    "type": {"id": 16, "name": "Shot"},
                    "possession": 2,
                    "possession_team": {"id": 1, "name": "Argentina"},
                    "team": {"id": 1, "name": "Argentina"},
                    "player": {"id": 10, "name": "Lionel Messi"},
                    "location": [108.0, 40.0],
                    "shot": {
                        "statsbomb_xg": 0.78,
                        "outcome": {"id": 97, "name": "Goal"},
                        "type": {"id": 88, "name": "Penalty"},
                        "end_location": [120.0, 38.0, 1.2],
                    },
                },
                {
                    "id": "00000000-0000-0000-0000-000000000005",
                    "index": 5,
                    "period": 1,
                    "timestamp": "00:45:00.000",
                    "minute": 45,
                    "second": 0,
                    "type": {"id": 34, "name": "Half End"},
                    "possession": 2,
                    "possession_team": {"id": 1, "name": "Argentina"},
                    "team": {"id": 1, "name": "Argentina"},
                },
                {
                    "id": "00000000-0000-0000-0000-000000000006",
                    "index": 6,
                    "period": 2,
                    "timestamp": "00:15:00.000",
                    "minute": 60,
                    "second": 0,
                    "type": {"id": 19, "name": "Substitution"},
                    "possession": 3,
                    "possession_team": {"id": 1, "name": "Argentina"},
                    "team": {"id": 1, "name": "Argentina"},
                    "player": {"id": 10, "name": "Lionel Messi"},
                    "substitution": {
                        "outcome": {"id": 103, "name": "Tactical"},
                        "replacement": {"id": 11, "name": "Angel Di Maria"},
                    },
                },
                {
                    "id": "00000000-0000-0000-0000-000000000007",
                    "index": 7,
                    "period": 2,
                    "timestamp": "00:30:00.000",
                    "minute": 75,
                    "second": 0,
                    "type": {"id": 22, "name": "Foul Committed"},
                    "possession": 4,
                    "possession_team": {"id": 1, "name": "Argentina"},
                    "team": {"id": 2, "name": "France"},
                    "player": {"id": 20, "name": "Kylian Mbappe"},
                    "foul_committed": {"card": {"id": 7, "name": "Red Card"}},
                },
                {
                    "id": "00000000-0000-0000-0000-000000000008",
                    "index": 8,
                    "period": 2,
                    "timestamp": "00:45:00.000",
                    "minute": 90,
                    "second": 0,
                    "type": {"id": 34, "name": "Half End"},
                    "possession": 4,
                    "possession_team": {"id": 1, "name": "Argentina"},
                    "team": {"id": 1, "name": "Argentina"},
                },
            ],
        )
    ]
    three_sixty = [
        (
            1001,
            [
                {
                    "event_uuid": "00000000-0000-0000-0000-000000000003",
                    "visible_area": [0.0, 0.0, 120.0, 80.0],
                    "freeze_frame": [
                        {"actor": True, "keeper": False, "teammate": True, "location": [-2.0, 82.0]}
                    ],
                }
            ],
        )
    ]
    return matches, events, lineups, three_sixty


class TestCoreNormalization(unittest.TestCase):
    def test_parse_timestamp_seconds(self) -> None:
        self.assertAlmostEqual(parse_timestamp_seconds("00:45:12.500"), 2712.5)
        self.assertAlmostEqual(parse_timestamp_seconds("00:00:00.275"), 0.275)

    def test_derive_player_intervals_handles_subs_and_red_cards(self) -> None:
        _, events, lineups, _ = _synthetic_raw_inputs()
        intervals = derive_match_player_intervals(1001, events[0][1], lineups[0][1])
        by_player = {row[2]: row for row in intervals}

        # Messi: 45m (P1) + 15m (P2) = 60.0m, subbed off
        self.assertAlmostEqual(by_player[10][8], 60.0)
        self.assertEqual(by_player[10][10], "Substitution - Off")
        # Di Maria: subbed on at 60m -> 30.0m
        self.assertAlmostEqual(by_player[11][8], 30.0)
        self.assertEqual(by_player[11][9], "Substitution - On")
        # Mbappe: red card at 75m -> 75.0m
        self.assertAlmostEqual(by_player[20][8], 75.0)
        self.assertEqual(by_player[20][10], "Red Card")

    def test_normalize_and_validate_synthetic_snapshot(self) -> None:
        matches, events, lineups, three_sixty = _synthetic_raw_inputs()
        dataset = normalize_snapshot(matches, events, lineups, three_sixty, "test-rev")
        validate_core_dataset(dataset)

        self.assertEqual(len(dataset.matches), 1)
        self.assertEqual(len(dataset.match_teams), 2)
        self.assertEqual(len(dataset.events), 8)
        self.assertEqual(len(dataset.shots), 1)
        self.assertEqual(len(dataset.passes), 1)
        self.assertEqual(len(dataset.event_360), 1)
        self.assertEqual(dataset.event_card_count, 1)
        # Absent booleans normalize to False; absent pass outcome stays None
        self.assertFalse(dataset.events[2][20])  # under_pressure
        self.assertIsNone(dataset.passes[0][17])  # outcome_name
        self.assertIsNone(dataset.shots[0][27])  # freeze_frame on penalty

    def test_validate_rejects_mismatched_goals_or_orphan_360(self) -> None:
        matches, events, lineups, three_sixty = _synthetic_raw_inputs()
        matches[0][1]["home_score"] = 2
        dataset = normalize_snapshot(matches, events, lineups, three_sixty, "test-rev")
        with self.assertRaises(ValueError):
            validate_core_dataset(dataset)

        matches[0][1]["home_score"] = 1
        three_sixty[0][1][0]["event_uuid"] = "00000000-0000-0000-0000-999999999999"
        dataset_orphan = normalize_snapshot(matches, events, lineups, three_sixty, "test-rev")
        with self.assertRaises(ValueError):
            validate_core_dataset(dataset_orphan)


@pytest.mark.integration
@unittest.skipUnless(_has_populated_core_db(), "Populated core PostgreSQL tables not available")
class TestCorePostgresParity(unittest.TestCase):
    def test_migrations_are_idempotent(self) -> None:
        applied = apply_migrations(resolve_dsn())
        self.assertEqual(applied, [])

    def test_world_cup_2022_parity_counts(self) -> None:
        with psycopg.connect(resolve_dsn()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM core.matches").fetchone()[0], 64)
            self.assertEqual(conn.execute("SELECT count(*) FROM core.teams").fetchone()[0], 32)
            self.assertEqual(conn.execute("SELECT count(*) FROM core.match_teams").fetchone()[0], 128)
            self.assertEqual(conn.execute("SELECT count(*) FROM core.lineups").fetchone()[0], 3244)
            self.assertEqual(conn.execute("SELECT count(*) FROM core.events").fetchone()[0], 234637)
            self.assertEqual(
                conn.execute("SELECT count(*) FROM core.events WHERE card_type IS NOT NULL").fetchone()[0],
                228,
            )
            self.assertEqual(conn.execute("SELECT count(*) FROM core.shots").fetchone()[0], 1494)
            self.assertEqual(
                conn.execute("SELECT count(*) FROM core.shots WHERE period < 5").fetchone()[0],
                1453,
            )
            self.assertEqual(
                conn.execute("SELECT count(*) FROM core.shots WHERE period = 5").fetchone()[0],
                41,
            )
            shot_goals = conn.execute(
                "SELECT count(*) FROM core.shots WHERE period < 5 AND outcome_name = 'Goal'"
            ).fetchone()[0]
            own_goals = conn.execute(
                "SELECT count(*) FROM core.events WHERE period < 5 AND type_id = 25"
            ).fetchone()[0]
            match_goals = conn.execute(
                "SELECT sum(home_score + away_score) FROM core.matches"
            ).fetchone()[0]
            self.assertEqual(shot_goals, 169)
            self.assertEqual(own_goals, 3)
            self.assertEqual(match_goals, 172)

            self.assertEqual(conn.execute("SELECT count(*) FROM core.passes").fetchone()[0], 68515)
            self.assertEqual(
                conn.execute("SELECT count(*) FROM core.passes WHERE outcome_name IS NULL").fetchone()[0],
                56346,
            )
            self.assertEqual(conn.execute("SELECT count(*) FROM core.event_360").fetchone()[0], 203882)
            self.assertEqual(
                conn.execute("SELECT count(*) FROM core.player_intervals WHERE minutes_played < 0").fetchone()[0],
                0,
            )


if __name__ == "__main__":
    unittest.main()
