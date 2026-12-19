"""Integration tests for FastAPI health and edition endpoints."""

import unittest

from fastapi.testclient import TestClient
import psycopg
import pytest

from backend.api.main import create_app
from data.ingestion.db import resolve_dsn


def _has_analytics_data() -> bool:
    try:
        with psycopg.connect(resolve_dsn()) as conn:
            row = conn.execute("SELECT count(*) FROM analytics.team_stats;").fetchone()
            return bool(row and row[0] == 32)
    except Exception:
        return False


@pytest.mark.integration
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

    def test_removed_explorer_routes_return_404(self) -> None:
        for path in ("/api/v1/players", "/api/v1/teams", "/api/v1/matches"):
            self.assertEqual(self.client.get(path).status_code, 404)
