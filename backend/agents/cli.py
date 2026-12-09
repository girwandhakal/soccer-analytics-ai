"""Interactive terminal CLI for the Phase 2 conversational SQL analyst."""

import argparse
import json
import sys
import time
from typing import Any
from uuid import uuid4

from backend.agents.graph import build_analyst_graph


def _format_step_usage(update: dict[str, Any]) -> str:
    step = update.get("last_step_usage") or {}
    in_tok = int(step.get("input_tokens", 0))
    out_tok = int(step.get("output_tokens", 0))
    if in_tok == 0 and out_tok == 0:
        return ""
    return (
        f" | tokens(in={in_tok}, cached={int(step.get('cached_tokens', 0))}, "
        f"out={out_tok}, reasoning={int(step.get('reasoning_tokens', 0))}) "
        f"cost=${float(step.get('estimated_cost_usd', 0.0)):.6f}"
    )


def _format_trace_summary(node_name: str, update: dict[str, Any]) -> str:
    if node_name == "load_session":
        return f"turn_index={update.get('turn_index')} history_msgs={len(update.get('history', []))}"
    if node_name == "plan_and_resolve":
        entities = update.get("resolved_entities") or {}
        players = [p["player_name"] for p in entities.get("players", [])]
        teams = [t["team_name"] for t in entities.get("teams", [])]
        return (
            f"intent={update.get('intent')} players={players} teams={teams} "
            f"filters={json.dumps(update.get('effective_filters', {}))}"
        )
    if node_name == "generate_sql":
        return f"sql={update.get('generated_sql')}"
    if node_name == "execute_sql":
        if update.get("sql_error"):
            return f"repair_attempt={update.get('repair_attempts')} error={update['sql_error']}"
        return f"rows={len(update.get('query_rows', []))} truncated={update.get('query_truncated')}"
    if node_name in {"synthesize_answer", "handle_failure"}:
        return f"status={update.get('status')}"
    return "ok"


def run_turn(
    app: Any,
    conversation_id: str,
    user_message: str,
    trace: bool = False,
) -> dict[str, Any]:
    """Execute one conversation turn, optionally printing per-node traces and token costs."""
    payload = {"conversation_id": conversation_id, "user_message": user_message}
    if not trace:
        return app.invoke(payload)

    state: dict[str, Any] = dict(payload)
    turn_start = time.perf_counter()
    prev_ts = turn_start
    for chunk in app.stream(payload, stream_mode="updates"):
        now = time.perf_counter()
        elapsed_ms = (now - prev_ts) * 1000.0
        prev_ts = now
        for node_name, update in chunk.items():
            usage_suffix = ""
            if update is None:
                summary = "ok"
            elif isinstance(update, dict):
                state.update(update)
                summary = _format_trace_summary(node_name, update)
                if node_name in {"plan_and_resolve", "generate_sql", "synthesize_answer"}:
                    usage_suffix = _format_step_usage(update)
            else:
                summary = str(update)
            print(f"[TRACE] {node_name} ({elapsed_ms:.0f}ms): {summary}{usage_suffix}")

    total_ms = (time.perf_counter() - turn_start) * 1000.0
    in_tok = int(state.get("input_tokens", 0))
    out_tok = int(state.get("output_tokens", 0))
    print(
        f"[TRACE] total ({total_ms:.0f}ms): "
        f"tokens(in={in_tok}, cached={int(state.get('cached_tokens', 0))}, "
        f"out={out_tok}, reasoning={int(state.get('reasoning_tokens', 0))}, total={in_tok + out_tok}) "
        f"est_cost=${float(state.get('estimated_cost_usd', 0.0)):.6f} "
        "(list rate; $0 if covered by data-sharing free tier)"
    )
    return state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--trace",
        action="store_true",
        help="Print step-by-step LangGraph node execution and timing",
    )
    args = parser.parse_args(argv)

    try:
        app = build_analyst_graph()
    except Exception as exc:
        print(f"Failed to initialize analyst: {exc}", file=sys.stderr)
        return 1

    conversation_id = str(uuid4())
    print(f"2022 World Cup SQL Analyst (conversation_id={conversation_id}, trace={args.trace})")
    print("Type a question, or 'exit' to quit.\n")

    while True:
        try:
            user_message = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not user_message or user_message.lower() in {"exit", "quit"}:
            break

        result = run_turn(app, conversation_id, user_message, trace=args.trace)
        print(f"\nAnalyst [{result.get('status')}]:\n{result.get('answer_markdown')}\n")
        if result.get("generated_sql"):
            print(f"[SQL] {result['generated_sql']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())