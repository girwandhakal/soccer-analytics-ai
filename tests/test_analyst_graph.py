"""Unit and mocked/live integration tests for the Phase 2 LangGraph analyst."""

from contextlib import redirect_stdout
import io
from typing import Any
import unittest
from uuid import uuid4

import psycopg
import pytest

from backend.agents.cli import run_turn
from backend.agents.cost import estimate_cost_usd
from backend.agents.graph import SQLCandidate, TurnPlan, build_analyst_graph
from backend.tools.resolve_entity import match_entity_candidates, resolve_entity
from data.ingestion.db import resolve_dsn


def _has_ai_schema() -> bool:
    try:
        with psycopg.connect(resolve_dsn()) as conn:
            row = conn.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_schema = 'ai' AND table_name = 'conversation_turns';"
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


class TestEntityResolver(unittest.TestCase):
    def test_accent_insensitive_matching(self) -> None:
        candidates = [
            {"player_id": 3009, "player_name": "Kylian Mbappé Lottin"},
            {"player_id": 5463, "player_name": "Luka Modrić"},
        ]
        self.assertEqual(
            match_entity_candidates("Mbappe", candidates, "player_name")[0]["player_id"],
            3009,
        )
        self.assertEqual(
            match_entity_candidates("Modric", candidates, "player_name")[0]["player_id"],
            5463,
        )

    @pytest.mark.integration
    @unittest.skipUnless(_has_ai_schema(), "Populated PostgreSQL analytics tables not available")
    def test_live_entity_resolution(self) -> None:
        messi = resolve_entity("Messi", "player")
        self.assertEqual(messi.status, "resolved")
        self.assertEqual(messi.matches[0]["team_name"], "Argentina")

        silva = resolve_entity("Silva", "player")
        self.assertEqual(silva.status, "ambiguous")
        self.assertGreater(len(silva.matches), 1)

        morocco = resolve_entity("Morocco", "team")
        self.assertEqual(morocco.status, "resolved")


@pytest.mark.integration
@unittest.skipUnless(_has_ai_schema(), "PostgreSQL ai schema not available")
class TestAnalystGraph(unittest.TestCase):
    def setUp(self) -> None:
        self.created_conversations: list[str] = []

    def tearDown(self) -> None:
        if not self.created_conversations:
            return
        with psycopg.connect(resolve_dsn()) as conn:
            for conv_id in self.created_conversations:
                conn.execute("DELETE FROM ai.conversations WHERE conversation_id = %s;", (conv_id,))
            conn.commit()

    def test_multi_turn_carryover_and_persistence(self) -> None:
        conv_id = str(uuid4())
        self.created_conversations.append(conv_id)
        fake_llm = _FakeLLM(
            plans=[
                TurnPlan(
                    intent="quantitative_sql",
                    player_queries=["Messi", "Mbappe"],
                    stage_filter="all",
                ),
                TurnPlan(
                    intent="quantitative_sql",
                    player_queries=[],
                    stage_filter="knockout",
                ),
            ],
            sqls=[
                SQLCandidate(
                    sql=(
                        "SELECT player_name, goals, xg, assists "
                        "FROM analytics.player_stats "
                        "WHERE player_id IN (5503, 3009) ORDER BY goals DESC"
                    ),
                    reasoning="Tournament comparison",
                ),
                SQLCandidate(
                    sql=(
                        "SELECT player_name, SUM(goals) AS goals "
                        "FROM analytics.player_match_stats "
                        "WHERE player_id IN (5503, 3009) AND stage_name <> 'Group Stage' "
                        "GROUP BY player_name ORDER BY goals DESC"
                    ),
                    reasoning="Knockout carryover",
                ),
            ],
            answers=["Messi scored 7 and Mbappe scored 8.", "In knockouts, Mbappe scored 5 and Messi scored 5."],
        )
        app = build_analyst_graph(llm=fake_llm)

        turn1 = app.invoke({"conversation_id": conv_id, "user_message": "Compare Messi and Mbappe"})
        self.assertEqual(turn1["status"], "answered")
        self.assertEqual(len(turn1["resolved_entities"]["players"]), 2)

        turn2 = app.invoke({"conversation_id": conv_id, "user_message": "Now show only knockout stage"})
        self.assertEqual(turn2["status"], "answered")
        self.assertEqual(turn2["effective_filters"]["stage"], "knockout")
        self.assertEqual(len(turn2["resolved_entities"]["players"]), 2)

        with psycopg.connect(resolve_dsn()) as conn:
            turns = conn.execute(
                "SELECT turn_index, status FROM ai.conversation_turns WHERE conversation_id = %s ORDER BY turn_index;",
                (conv_id,),
            ).fetchall()
        self.assertEqual(turns, [(1, "answered"), (2, "answered")])

    def test_ambiguous_entity_requests_clarification(self) -> None:
        conv_id = str(uuid4())
        self.created_conversations.append(conv_id)
        fake_llm = _FakeLLM(
            plans=[TurnPlan(intent="quantitative_sql", player_queries=["Silva"])],
            sqls=[],
            answers=[],
        )
        app = build_analyst_graph(llm=fake_llm)
        result = app.invoke({"conversation_id": conv_id, "user_message": "How many passes did Silva make?"})
        self.assertEqual(result["status"], "clarification")
        self.assertIn("multiple players", result["answer_markdown"])
        self.assertEqual(
            [step["label"] for step in result["reasoning_steps"]], ["Understanding question"]
        )

    def test_sql_repair_loop_recovers_from_disallowed_table(self) -> None:
        conv_id = str(uuid4())
        self.created_conversations.append(conv_id)
        fake_llm = _FakeLLM(
            plans=[TurnPlan(intent="quantitative_sql")],
            sqls=[
                SQLCandidate(sql="SELECT count(*) FROM core.events", reasoning="Wrong schema"),
                SQLCandidate(
                    sql="SELECT team_name, goals_for FROM analytics.team_stats ORDER BY goals_for DESC LIMIT 3",
                    reasoning="Repaired to analytics.team_stats",
                ),
            ],
            answers=["Top teams retrieved."],
        )
        app = build_analyst_graph(llm=fake_llm)
        result = app.invoke({"conversation_id": conv_id, "user_message": "Top 3 teams by goals?"})
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["repair_attempts"], 1)
        self.assertEqual(len(result["query_rows"]), 3)
        self.assertEqual(
            [step["label"] for step in result["reasoning_steps"]],
            [
                "Understanding question",
                "Generating query",
                "Checking results",
                "Retrying query",
                "Checking results",
                "Preparing visualization",
                "Writing answer",
            ],
        )

    def test_cli_trace_streams_node_updates(self) -> None:
        conv_id = str(uuid4())
        self.created_conversations.append(conv_id)
        fake_llm = _FakeLLM(
            plans=[TurnPlan(intent="quantitative_sql", team_queries=["Morocco"])],
            sqls=[
                SQLCandidate(
                    sql="SELECT team_name, goals_for FROM analytics.team_stats WHERE team_id = 788 LIMIT 1",
                    reasoning="Morocco goals",
                )
            ],
            answers=["Morocco scored 6 goals."],
        )
        app = build_analyst_graph(llm=fake_llm)
        buf = io.StringIO()
        with redirect_stdout(buf):
            result = run_turn(app, conv_id, "How many goals did Morocco score?", trace=True)

        trace_output = buf.getvalue()
        self.assertEqual(result["status"], "answered")
        self.assertEqual(
            [step["label"] for step in result["reasoning_steps"]],
            ["Understanding question", "Generating query", "Checking results", "Preparing visualization", "Writing answer"],
        )
        for node in ("load_session", "plan_and_resolve", "generate_sql", "execute_sql", "synthesize_answer", "save_turn", "total"):
            self.assertIn(f"[TRACE] {node}", trace_output)

    def test_token_cost_tracker_computes_gpt6_luna_cost(self) -> None:
        self.assertAlmostEqual(estimate_cost_usd("gpt-6-luna", 1_000_000, 0, 1_000_000), 0.60)
        self.assertAlmostEqual(estimate_cost_usd("gpt-6-luna", 1_000_000, 1_000_000, 0), 0.01)

    def test_conversation_turns_has_token_cost_columns(self) -> None:
        conv_id = str(uuid4())
        self.created_conversations.append(conv_id)
        fake_llm = _FakeLLM(
            plans=[TurnPlan(intent="quantitative_sql", team_queries=["Morocco"])],
            sqls=[
                SQLCandidate(
                    sql="SELECT team_name, goals_for FROM analytics.team_stats WHERE team_id = 788 LIMIT 1",
                    reasoning="Morocco goals",
                )
            ],
            answers=["Morocco scored 6 goals."],
        )
        app = build_analyst_graph(llm=fake_llm)
        app.invoke({"conversation_id": conv_id, "user_message": "How many goals did Morocco score?"})
        with psycopg.connect(resolve_dsn()) as conn:
            row = conn.execute(
                """
                SELECT model_name, input_tokens, cached_tokens, output_tokens, reasoning_tokens, estimated_cost_usd
                FROM ai.conversation_turns
                WHERE conversation_id = %s;
                """,
                (conv_id,),
            ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "gpt-6-luna")
        self.assertEqual(row[1:], (0, 0, 0, 0, 0.0))


if __name__ == "__main__":
    unittest.main()
