"""Integration tests for FastAPI conversation creation and SSE turn streaming."""

import json
from typing import Any
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
import pytest

from backend.agents.graph import SQLCandidate, TurnPlan, build_analyst_graph
from backend.api.main import create_app
from data.ingestion.db import resolve_dsn


def _has_turn_api_schema() -> bool:
    try:
        with psycopg.connect(resolve_dsn()) as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = 'ai'
                  AND table_name = 'conversation_turns'
                  AND column_name = 'client_turn_id';
                """
            ).fetchone()
            return row is not None
    except Exception:
        return False


class _FakeStructuredWrapper:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = responses

    def invoke(self, _prompt: str, **_kwargs: Any) -> Any:
        return self._responses.pop(0)


class _FakeLLM:
    def __init__(self, plans: list[TurnPlan], sqls: list[SQLCandidate], answers: list[str]) -> None:
        self._plans = plans
        self._sqls = sqls
        self._answers = answers

    def with_structured_output(self, schema: type[Any]) -> _FakeStructuredWrapper:
        if schema is TurnPlan:
            return _FakeStructuredWrapper(self._plans)
        if schema is SQLCandidate:
            return _FakeStructuredWrapper(self._sqls)
        raise AssertionError(f"Unexpected schema: {schema}")

    def invoke(self, _prompt: str, **_kwargs: Any) -> str:
        return self._answers.pop(0)


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


@pytest.mark.integration
@unittest.skipUnless(_has_turn_api_schema(), "PostgreSQL 006 turn API migration not available")
class TestApiChatSSE(unittest.TestCase):
    def setUp(self) -> None:
        self.created_conversations: list[str] = []

    def tearDown(self) -> None:
        if not self.created_conversations:
            return
        with psycopg.connect(resolve_dsn()) as conn:
            for conv_id in self.created_conversations:
                conn.execute("DELETE FROM ai.conversations WHERE conversation_id = %s;", (conv_id,))
            conn.commit()

    def test_conversation_history_lists_recent_chats_and_deletes_them(self) -> None:
        with TestClient(create_app(graph=object())) as client:
            first = client.post("/api/v1/conversations").json()["conversation_id"]
            second = client.post("/api/v1/conversations").json()["conversation_id"]
            self.created_conversations.extend([first, second])
            with psycopg.connect(resolve_dsn()) as conn:
                conn.execute(
                    "UPDATE ai.conversations SET updated_at = now() + interval '1 minute' "
                    "WHERE conversation_id = %s",
                    (first,),
                )

            response = client.get("/api/v1/conversations")
            self.assertEqual(response.status_code, 200)
            chats = [chat for chat in response.json() if chat["conversation_id"] in (first, second)]
            self.assertEqual([chat["conversation_id"] for chat in chats], [first, second])
            self.assertEqual(chats[0]["title"], "New Chat")
            self.assertEqual(chats[0]["turn_count"], 0)
            self.assertEqual(client.delete(f"/api/v1/conversations/{first}").status_code, 204)
            self.assertEqual(client.get(f"/api/v1/conversations/{first}").status_code, 404)
            self.assertEqual(client.delete(f"/api/v1/conversations/{first}").status_code, 404)

    def test_sse_turn_streaming_visuals_and_idempotency(self) -> None:
        fake_llm = _FakeLLM(
            plans=[
                TurnPlan(
                    intent="quantitative_sql",
                    player_queries=["Messi", "Mbappe"],
                    stage_filter="all",
                )
            ],
            sqls=[
                SQLCandidate(
                    sql=(
                        "SELECT player_name, goals "
                        "FROM analytics.player_stats "
                        "WHERE player_id IN (5503, 3009) ORDER BY goals DESC"
                    ),
                    reasoning="Compare tournament goals and xG.",
                )
            ],
            answers=["Kylian Mbappé scored 8 goals while Lionel Messi scored 7."],
        )
        client = TestClient(create_app(graph=build_analyst_graph(llm=fake_llm)))

        conv_res = client.post("/api/v1/conversations", json={"competition_id": 43, "season_id": 106})
        self.assertEqual(conv_res.status_code, 201)
        conv_id = conv_res.json()["conversation_id"]
        self.created_conversations.append(conv_id)

        client_turn_id = str(uuid4())
        msg = "Create a pie chart comparing Messi and Mbappe's goals"
        sse_res = client.post(
            f"/api/v1/conversations/{conv_id}/turns",
            json={"client_turn_id": client_turn_id, "message": msg},
        )
        self.assertEqual(sse_res.status_code, 200)
        events = _parse_sse(sse_res.text)
        event_names = [ev for ev, _ in events]
        self.assertEqual(event_names[0], "turn_started")
        self.assertIn("progress", event_names)
        self.assertIn("tool_start", event_names)
        self.assertIn("tool_result", event_names)
        self.assertIn("visuals", event_names)
        self.assertIn("text_delta", event_names)
        self.assertEqual(event_names[-1], "response")
        self.assertLess(event_names.index("tool_start"), event_names.index("tool_result"))
        self.assertLess(event_names.index("tool_result"), event_names.index("text_delta"))
        labels = [
            "Understanding question",
            "Generating query",
            "Checking results",
            "Preparing visualization",
            "Writing answer",
        ]
        self.assertEqual(
            [(data["label"], data["phase"]) for event, data in events if event == "progress"],
            [(label, phase) for label in labels for phase in ("start", "done")],
        )

        final_payload = events[-1][1]
        self.assertEqual(final_payload["status"], "answered")
        self.assertFalse(final_payload["replayed"])
        self.assertEqual(len(final_payload["datasets"]), 1)
        self.assertEqual(len(final_payload["charts"]), 1)
        self.assertEqual(final_payload["charts"][0]["type"], "pie_chart")
        self.assertEqual([step["label"] for step in final_payload["reasoning_steps"]], labels)

        # Duplicate client_turn_id with identical message replays stored response without invoking LLM again.
        replay_res = client.post(
            f"/api/v1/conversations/{conv_id}/turns",
            json={"client_turn_id": client_turn_id, "message": msg},
        )
        self.assertEqual(replay_res.status_code, 200)
        replay_events = _parse_sse(replay_res.text)
        self.assertEqual(replay_events[-1][0], "response")
        self.assertTrue(replay_events[-1][1]["replayed"])
        self.assertEqual(replay_events[-1][1]["reasoning_steps"], final_payload["reasoning_steps"])

        # Reusing client_turn_id with a different message must return 409 Conflict.
        conflict_res = client.post(
            f"/api/v1/conversations/{conv_id}/turns",
            json={"client_turn_id": client_turn_id, "message": "Different prompt"},
        )
        self.assertEqual(conflict_res.status_code, 409)

        # Persisted conversation history includes datasets and charts.
        history_res = client.get(f"/api/v1/conversations/{conv_id}")
        self.assertEqual(history_res.status_code, 200)
        turns = history_res.json()["turns"]
        self.assertEqual(len(turns), 1)
        self.assertEqual(len(turns[0]["charts"]), 1)

    def test_concurrent_inflight_turn_returns_409(self) -> None:
        client = TestClient(create_app(graph=build_analyst_graph(llm=_FakeLLM([], [], []))))
        conv_id = client.post("/api/v1/conversations").json()["conversation_id"]
        self.created_conversations.append(conv_id)

        with psycopg.connect(resolve_dsn()) as conn:
            conn.execute(
                """
                INSERT INTO ai.conversation_turns (
                    turn_id, conversation_id, client_turn_id, turn_index,
                    user_message, status, turn_state, answer_markdown
                ) VALUES (%s, %s, %s, 1, 'In progress', 'in_flight', 'in_flight', '');
                """,
                (str(uuid4()), conv_id, str(uuid4())),
            )
            conn.commit()

        res = client.post(
            f"/api/v1/conversations/{conv_id}/turns",
            json={"client_turn_id": str(uuid4()), "message": "New turn"},
        )
        self.assertEqual(res.status_code, 409)
