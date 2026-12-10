"""Select supported prompts for the chat composer."""

from itertools import cycle
import re
from typing import Any, Iterator
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from backend.api.schemas import ChatRecommendation
from data.ingestion.db import resolve_dsn


STARTER_VISUALIZATIONS = (
    "Show a shot map for Argentina at the 2022 World Cup.",
    "Chart expected goals by team at the 2022 World Cup.",
    "Show France's passing network in the 2022 World Cup final.",
    "Plot xG over time for Argentina and France in the final.",
    "Chart goals vs. expected goals for the 2022 semifinalists.",
    "Show a shot map for Japan against Germany.",
    "Chart the top five players by expected assists.",
    "Show Morocco's passing network against Spain.",
    "Plot shots vs. expected goals for each team.",
    "Chart pass completion for the 2022 quarterfinalists.",
    "Show a shot map for the Netherlands against Argentina.",
    "Chart progressive passes for the top ten midfielders.",
)
STARTER_QUERIES = (
    "Who had the most non-penalty expected goals at the 2022 World Cup?",
    "Which team scored the most goals in the group stage?",
    "How many shots did Morocco take at the 2022 World Cup?",
    "How many key passes did Lionel Messi make?",
    "Which team completed the most progressive passes?",
    "How many shots did Japan take against Germany?",
    "Who had the most tackles and interceptions?",
    "What was Harry Kane's total expected assists?",
    "Which team conceded the fewest group-stage goals?",
    "What was England's pass completion rate against France?",
    "How many non-penalty goals did Kylian Mbappé score?",
    "Which team took the most shots in the knockout stage?",
)


def load_context(conversation_id: UUID, dsn: str | None) -> dict[str, Any] | None:
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        return conn.execute(
            """
            SELECT t.user_message, t.resolved_entities, t.effective_filters
            FROM ai.conversations c
            LEFT JOIN LATERAL (
                SELECT user_message, resolved_entities, effective_filters
                FROM ai.conversation_turns
                WHERE conversation_id = c.conversation_id AND turn_state = 'completed'
                ORDER BY turn_index DESC
                LIMIT 1
            ) t ON true
            WHERE c.conversation_id = %s;
            """,
            (str(conversation_id),),
        ).fetchone()


def _contextual_prompts(context: dict[str, Any]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    message = context.get("user_message") or ""
    if re.search(r"\bworld cup final\b|\bthe final(?=[?.!,]|$)", message, re.IGNORECASE):
        return (
            (
                "Show a shot map for Argentina vs. France in the 2022 World Cup final.",
                "Chart shots on target by team in the 2022 World Cup final.",
            ),
            (
                "Which team had higher expected goals in the 2022 World Cup final?",
                "How many shots did each team take in the 2022 World Cup final?",
            ),
        )

    entities = context.get("resolved_entities") or {}
    stage = (context.get("effective_filters") or {}).get("stage")
    scope = {
        "group": "in the 2022 World Cup group stage",
        "knockout": "in the 2022 World Cup knockout stage",
    }.get(stage, "at the 2022 World Cup")
    for kind in ("player", "team"):
        matches = entities.get(f"{kind}s") or []
        if matches:
            name = " ".join(matches[-1][f"{kind}_name"].split())
            return (
                (
                    f"Show a shot map for {name} {scope}.",
                    f"Chart goals vs. expected goals for {name} {scope}.",
                ),
                (
                    f"What was the total expected goals for {name} {scope}?",
                    f"How many key passes did {name} make {scope}?",
                ),
            )
    if stage in ("group", "knockout"):
        return (
            (
                f"Chart expected goals by team {scope}.",
                f"Chart the top five teams by progressive passes {scope}.",
            ),
            (
                f"Which team conceded the fewest goals {scope}?",
                f"Which player made the most key passes {scope}?",
            ),
        )
    return (), ()


def rotating_prompts(context: dict[str, Any]) -> Iterator[ChatRecommendation]:
    contextual_visuals, contextual_queries = _contextual_prompts(context)
    visuals = dict.fromkeys((*contextual_visuals, *STARTER_VISUALIZATIONS))
    queries = dict.fromkeys((*contextual_queries, *STARTER_QUERIES))
    last_question = (context.get("user_message") or "").strip().casefold().rstrip(".?!")
    visual_cycle = cycle(prompt for prompt in visuals if prompt.casefold().rstrip(".?!") != last_question)
    query_cycle = cycle(prompt for prompt in queries if prompt.casefold().rstrip(".?!") != last_question)
    for visual, query in zip(visual_cycle, query_cycle):
        yield ChatRecommendation(kind="visualization", prompt=visual)
        yield ChatRecommendation(kind="query", prompt=query)
