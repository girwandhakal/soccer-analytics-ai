"""Verify recommendation timing without waiting for the real cadence."""

import asyncio
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.api.main import create_app


class TestChatRecommendations(unittest.IsolatedAsyncioTestCase):
    async def read_feed(self, query: bytes = b"", count: int = 26):
        events = []
        delays = []
        disconnected = asyncio.Event()
        pending_delay = asyncio.Event()
        cancelled = asyncio.Event()

        async def receive():
            await disconnected.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.start":
                self.assertEqual(message["status"], 200)
                headers = dict(message["headers"])
                self.assertTrue(headers[b"content-type"].startswith(b"text/event-stream"))
            else:
                event, payload = message["body"].decode().strip().splitlines()
                self.assertEqual(event, "event: recommendation")
                events.append((sum(delays), json.loads(payload.removeprefix("data: "))))
                if len(events) == count:
                    disconnected.set()

        async def advance_clock(seconds):
            if disconnected.is_set():
                try:
                    await pending_delay.wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise
            delays.append(seconds)
            await asyncio.sleep(0)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "method": "GET",
            "path": "/api/v1/chat/recommendations",
            "query_string": query,
            "headers": [],
        }
        with patch("backend.api.main.sleep", advance_clock):
            await asyncio.wait_for(create_app()(scope, receive, send), timeout=5)
        self.assertTrue(cancelled.is_set())
        return events

    async def test_unsaved_chat_rotates_without_reading_conversations(self):
        with patch("backend.api.recommendations.load_context") as load_context:
            events = await self.read_feed()
        load_context.assert_not_called()
        self.assertEqual([time for time, _ in events], list(range(0, 130, 5)))
        self.assertEqual([data["kind"] for _, data in events], ["visualization", "query"] * 13)
        prompts = [data["prompt"] for _, data in events]
        self.assertEqual(len(set(prompts[:24])), 24)
        self.assertEqual(prompts[24:], prompts[:2])

    async def test_followup_uses_scoped_context_or_starter_fallback(self):
        conversation_id = uuid4()
        query = f"conversation_id={conversation_id}".encode()
        context = {
            "resolved_entities": {"teams": [{"team_name": "Morocco"}]},
            "effective_filters": {"stage": "knockout"},
        }
        with patch("backend.api.recommendations.load_context", return_value=context) as load_context:
            events = await self.read_feed(query, count=4)
        load_context.assert_called_once_with(conversation_id, None)
        for _, data in events:
            self.assertIn("Morocco", data["prompt"])
            self.assertIn("knockout stage", data["prompt"])

        with patch("backend.api.recommendations.load_context", return_value={}):
            events = await self.read_feed(query, count=2)
        self.assertEqual(events, await self.read_feed(count=2))

    def test_invalid_and_unknown_conversations(self):
        with TestClient(create_app()) as client:
            with patch("backend.api.recommendations.load_context", return_value=None):
                path = "/api/v1/chat/recommendations"
                self.assertEqual(client.get(path, params={"conversation_id": "invalid"}).status_code, 422)
                self.assertEqual(client.get(path, params={"conversation_id": str(uuid4())}).status_code, 404)
