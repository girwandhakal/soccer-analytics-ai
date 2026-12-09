"""Integration tests for FastAPI REST explorer endpoints."""

import unittest

from fastapi.testclient import TestClient
import psycopg

from backend.api.main import create_app
from data.ingestion.db import resolve_dsn


def _has_analytics_data() -> bool:
    try:
        with psycopg.connect(resolve_dsn()) as conn:
            row = conn.execute("SELECT count(*) FROM analytics.team_stats;").fetchone()
            return bool(row and row[0] == 32)
    except Exception:
        return False


@unittest.skipUnless(_has_analytics_data(), "Populated PostgreSQL analytics schema not available")
class TestApiExplorers(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(create_app())

    def test_health_and_editions(self) -> None:
        health = self.client.get("/api/v1/health")
        self.assertEqual(health.status_code, 200)
        body = health.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["matches_count"], 64)
        self.assertEqual(body["teams_count"], 32)
        self.assertEqual(body["players_count"], 681)

        editions = self.client.get("/api/v1/editions")
        self.assertEqual(editions.status_code, 200)
        items = editions.json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["competition_id"], 43)
        self.assertEqual(items[0]["season_id"], 106)
        self.assertEqual(items[0]["matches_count"], 64)

    def test_players_list_filter_sort_and_detail(self) -> None:
        res = self.client.get("/api/v1/players?sort=goals&order=desc&limit=5")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["total"], 681)
        self.assertEqual(len(data["items"]), 5)
        top_player_id = data["items"][0]["player_id"]
        self.assertGreaterEqual(data["items"][0]["goals"], data["items"][1]["goals"])

        detail = self.client.get(f"/api/v1/players/{top_player_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["player"]["player_id"], top_player_id)
        self.assertGreater(len(detail.json()["matches"]), 0)

        invalid_sort = self.client.get("/api/v1/players?sort=DROP_TABLE")
        self.assertEqual(invalid_sort.status_code, 422)

        missing = self.client.get("/api/v1/players/99999999")
        self.assertEqual(missing.status_code, 404)

    def test_teams_list_and_detail(self) -> None:
        res = self.client.get("/api/v1/teams?limit=32")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["total"], 32)
        team_id = data["items"][0]["team_id"]

        detail = self.client.get(f"/api/v1/teams/{team_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertGreater(len(detail.json()["matches"]), 0)
        self.assertGreater(len(detail.json()["squad"]), 0)

        self.assertEqual(self.client.get("/api/v1/teams/99999999").status_code, 404)

    def test_matches_detail_and_events(self) -> None:
        res = self.client.get("/api/v1/matches?stage_name=Final")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["total"], 1)
        final_id = data["items"][0]["match_id"]

        all_matches = self.client.get("/api/v1/matches?limit=10")
        self.assertEqual(all_matches.json()["total"], 64)

        detail = self.client.get(f"/api/v1/matches/{final_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.json()["team_stats"]), 2)
        self.assertGreater(len(detail.json()["lineups"]), 20)
        self.assertGreater(len(detail.json()["shots"]), 0)

        events = self.client.get(f"/api/v1/matches/{final_id}/events?period=1&limit=25")
        self.assertEqual(events.status_code, 200)
        self.assertEqual(len(events.json()["items"]), 25)
        self.assertGreater(events.json()["total"], 25)

        self.assertEqual(self.client.get("/api/v1/matches/99999999/events").status_code, 404)
