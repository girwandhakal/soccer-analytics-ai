"""Integration tests for FastAPI custom dashboard endpoints."""

from concurrent.futures import ThreadPoolExecutor
import unittest

from fastapi.testclient import TestClient
import psycopg
import pytest

from backend.api.main import create_app
from data.ingestion.db import resolve_dsn


def _has_db() -> bool:
    try:
        with psycopg.connect(resolve_dsn()) as conn:
            conn.execute("SELECT 1;")
            return True
    except Exception:
        return False


def _sample_widget_payload(title: str = "Top Goal Scorers") -> dict:
    return {
        "chart": {
            "id": "chart_1",
            "type": "bar_chart",
            "title": title,
            "data_source": "ds_1",
            "x_key": "player_name",
            "y_key": "goals",
        },
        "dataset": {
            "id": "ds_1",
            "title": title,
            "columns": [
                {"key": "player_name", "label": "Player", "type": "string"},
                {"key": "goals", "label": "Goals", "type": "integer"},
            ],
            "rows": [
                {"player_name": "Kylian Mbappé", "goals": 8},
                {"player_name": "Lionel Messi", "goals": 7},
            ],
        },
    }


@pytest.mark.integration
@unittest.skipUnless(_has_db(), "PostgreSQL not available")
class TestApiDashboards(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(create_app())

    def setUp(self) -> None:
        self._created_ids: list[str] = []

    def tearDown(self) -> None:
        if not self._created_ids:
            return
        with psycopg.connect(resolve_dsn()) as conn:
            conn.execute(
                "DELETE FROM ai.dashboards WHERE dashboard_id = ANY(%s::uuid[]);",
                (self._created_ids,),
            )
            conn.commit()

    def test_concurrent_creates_leave_one_current_dashboard(self) -> None:
        def create_dashboard(_: int):
            return self.client.post("/api/v1/dashboards", json={"title": "Concurrent dashboard"})

        with ThreadPoolExecutor(max_workers=4) as executor:
            responses = list(executor.map(create_dashboard, range(4)))

        self._created_ids.extend(
            response.json()["dashboard_id"] for response in responses if response.status_code == 201
        )
        self.assertEqual([response.status_code for response in responses], [201] * 4)
        self.assertEqual(len({response.json()["title"] for response in responses}), 4)
        current = [row for row in self.client.get("/api/v1/dashboards").json() if row["is_current"]]
        self.assertEqual(len(current), 1)
        self.assertIn(current[0]["dashboard_id"], self._created_ids)

    def test_dashboard_lifecycle_and_widget_layout(self) -> None:
        created_a = self.client.post("/api/v1/dashboards", json={"title": "Test Dash A"})
        self.assertEqual(created_a.status_code, 201)
        dash_a_id = created_a.json()["dashboard_id"]
        self._created_ids.append(dash_a_id)

        created_b = self.client.post("/api/v1/dashboards", json={"title": "Test Dash B"})
        self.assertEqual(created_b.status_code, 201)
        dash_b_id = created_b.json()["dashboard_id"]
        self._created_ids.append(dash_b_id)

        dup_a = self.client.post("/api/v1/dashboards", json={"title": "Test Dash A"})
        self.assertEqual(dup_a.status_code, 201)
        dup_a_id = dup_a.json()["dashboard_id"]
        self._created_ids.append(dup_a_id)
        self.assertEqual(dup_a.json()["title"], "Test Dash A (1)")

        dup_a2 = self.client.post("/api/v1/dashboards", json={"title": "Test Dash A"})
        self.assertEqual(dup_a2.status_code, 201)
        dup_a2_id = dup_a2.json()["dashboard_id"]
        self._created_ids.append(dup_a2_id)
        self.assertEqual(dup_a2.json()["title"], "Test Dash A (2)")

        listing = self.client.get("/api/v1/dashboards")
        self.assertEqual(listing.status_code, 200)
        ids = [d["dashboard_id"] for d in listing.json()]
        self.assertIn(dash_a_id, ids)
        self.assertIn(dash_b_id, ids)

        renamed = self.client.patch(f"/api/v1/dashboards/{dash_a_id}", json={"title": "Knockout Visuals"})
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.json()["title"], "Knockout Visuals")

        w1 = self.client.post(f"/api/v1/dashboards/{dash_a_id}/widgets", json=_sample_widget_payload("Chart 1"))
        self.assertEqual(w1.status_code, 201)
        w2 = self.client.post(f"/api/v1/dashboards/{dash_a_id}/widgets", json=_sample_widget_payload("Chart 2"))
        self.assertEqual(w2.status_code, 201)
        w1_id = w1.json()["widget_id"]
        w2_id = w2.json()["widget_id"]

        layout_res = self.client.put(
            f"/api/v1/dashboards/{dash_a_id}/layout",
            json={
                "items": [
                    {"widget_id": w2_id, "x": 0, "y": 0, "w": 6, "h": 9},
                    {"widget_id": w1_id, "x": 6, "y": 0, "w": 6, "h": 8},
                ]
            },
        )
        self.assertEqual(layout_res.status_code, 200)
        reloaded = layout_res.json()["widgets"]
        self.assertEqual(reloaded[0]["widget_id"], w2_id)
        self.assertEqual(reloaded[0]["h"], 9)
        self.assertEqual(reloaded[1]["widget_id"], w1_id)
        self.assertEqual(reloaded[1]["x"], 6)

        renamed_widget = self.client.patch(
            f"/api/v1/dashboards/{dash_a_id}/widgets/{w2_id}",
            json={"title": "Golden Boot Leaders"},
        )
        self.assertEqual(renamed_widget.status_code, 200)
        self.assertEqual(renamed_widget.json()["widgets"][0]["chart"]["title"], "Golden Boot Leaders")

        deleted_widget = self.client.delete(f"/api/v1/dashboards/{dash_a_id}/widgets/{w2_id}")
        self.assertEqual(deleted_widget.status_code, 200)
        self.assertEqual(len(deleted_widget.json()["widgets"]), 1)
        self.assertEqual(deleted_widget.json()["widgets"][0]["widget_id"], w1_id)

        deleted_b = self.client.delete(f"/api/v1/dashboards/{dash_b_id}")
        self.assertEqual(deleted_b.status_code, 204)
        self.assertEqual(self.client.get(f"/api/v1/dashboards/{dash_b_id}").status_code, 404)
