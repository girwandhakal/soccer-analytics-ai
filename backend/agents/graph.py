"""LangGraph workflow for the Phase 2 conversational SQL analyst."""

import json
import re
from time import perf_counter
from typing import Any
from uuid import uuid4

from langchain_openai import ChatOpenAI
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from backend.agents.cost import TokenCostTracker, estimate_cost_usd
from backend.agents.comparison import run_comparison_tool
from backend.agents.state import AnalystState, TurnPlan, tactical_context
from backend.agents.tracing import (
    classify_sql_error,
    record_llm_cost,
    record_sql_outcome,
    record_sql_repair,
    record_tool_invocation,
    record_turn_metrics,
    sanitize_user_text,
    trace_span,
)
from backend.api.schemas import ChartSpec, DatasetSpec, SequenceFilters, VisualPlan
from backend.api.visuals import (
    ChartValidationError,
    build_visual_payload,
    summarize_dataset_for_planner,
    validate_charts_against_datasets,
)
from backend.sql.executor import execute_readonly_sql
from backend.sql.schema_context import build_schema_context
from backend.sql.validator import SQLValidationError
from backend.tools.resolve_entity import resolve_entity
from backend.tools.search_sequences import SequenceNotFound, resolve_goal_reference, search_tactical_sequences
from backend.tools.spatial import (
    generate_pass_network,
    generate_pitch_heatmap,
    generate_shot_map,
    generate_xg_race,
)
from data.ingestion.db import resolve_dsn, resolve_env


MAX_REPAIR_ATTEMPTS = 2
PROMPT_SCHEMA_VERSION = "v1.0.0"

PIE_CHART_REQUEST = re.compile(r"\bpie[\s-]+chart\b", re.IGNORECASE)
VISUAL_FORMAT_REQUEST = re.compile(r"\b(?:chart|graph|plot|table|visuali[sz]e)\b", re.IGNORECASE)
DEFAULT_MODEL = "gpt-6-luna"


class SQLCandidate(BaseModel):
    sql: str = Field(
        description="Single PostgreSQL SELECT query against approved analytics.* tables or views."
    )
    reasoning: str = Field(
        description="Short explanation of the chosen tables, filters, and metrics."
    )


def create_default_llm() -> ChatOpenAI:
    """Create the configured OpenAI chat model (defaults to gpt-6-luna)."""
    api_key = resolve_env("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY not found in environment or .env.")
    model = resolve_env("OPENAI_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL
    return ChatOpenAI(model=model, api_key=api_key)


def _format_history(history: list[dict[str, str]]) -> str:
    if not history:
        return "(none)"
    return "\n".join(f"Turn {i + 1} | {h['role']}: {h['content']}" for i, h in enumerate(history))


def _append_step(
    state: AnalystState, step: str, label: str, detail: str
) -> list[dict[str, Any]]:
    steps = list(state.get("reasoning_steps", []))
    steps.append({"step": step, "label": label, "detail": detail})
    return steps


def _resolve_model_name(llm: Any) -> str:
    return str(
        getattr(llm, "model_name", None)
        or getattr(llm, "model", None)
        or resolve_env("OPENAI_MODEL", DEFAULT_MODEL)
        or DEFAULT_MODEL
    )


def _emit(payload: dict[str, Any]) -> None:
    try:
        writer = get_stream_writer()
        if writer is not None:
            writer(payload)
    except RuntimeError:
        pass


def _extract_text(content: Any) -> str:
    if isinstance(content, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    return str(content or "")


def _accumulate_usage(
    tracker: TokenCostTracker, model_name: str, state: AnalystState
) -> dict[str, Any]:
    step = tracker.as_dict()
    total_in = int(state.get("input_tokens", 0)) + step["input_tokens"]
    total_cached = int(state.get("cached_tokens", 0)) + step["cached_tokens"]
    total_out = int(state.get("output_tokens", 0)) + step["output_tokens"]
    total_reasoning = int(state.get("reasoning_tokens", 0)) + step["reasoning_tokens"]
    return {
        "model_name": model_name,
        "input_tokens": total_in,
        "cached_tokens": total_cached,
        "output_tokens": total_out,
        "reasoning_tokens": total_reasoning,
        "estimated_cost_usd": estimate_cost_usd(model_name, total_in, total_cached, total_out),
        "last_step_usage": step,
    }


def _invoke_tracked(
    runnable: Any,
    prompt: str,
    model_name: str,
    state: AnalystState,
    *,
    span_name: str = "llm_call",
) -> tuple[Any, dict[str, Any]]:
    tracker = TokenCostTracker(model_name=model_name)
    with trace_span(
        span_name,
        as_type="generation",
        metadata={"model_name": model_name, "prompt_version": PROMPT_SCHEMA_VERSION},
    ) as span:
        result = runnable.invoke(prompt, config={"callbacks": [tracker]})
        usage = _accumulate_usage(tracker, model_name, state)
        step = usage["last_step_usage"]
        record_llm_cost(model_name, float(step.get("estimated_cost_usd", 0.0)))
        span.update(
            metadata={
                "input_tokens": step["input_tokens"],
                "cached_tokens": step["cached_tokens"],
                "output_tokens": step["output_tokens"],
                "reasoning_tokens": step["reasoning_tokens"],
                "estimated_cost_usd": step["estimated_cost_usd"],
            }
        )
    return result, usage


def _stream_tracked(
    llm: Any,
    prompt: str,
    model_name: str,
    state: AnalystState,
    *,
    span_name: str = "llm_stream",
) -> tuple[str, dict[str, Any]]:
    tracker = TokenCostTracker(model_name=model_name)
    chunks: list[str] = []
    with trace_span(
        span_name,
        as_type="generation",
        metadata={"model_name": model_name, "prompt_version": PROMPT_SCHEMA_VERSION},
    ) as span:
        if hasattr(llm, "stream"):
            for chunk in llm.stream(prompt, config={"callbacks": [tracker]}):
                delta = _extract_text(getattr(chunk, "content", chunk))
                if delta:
                    chunks.append(delta)
                    _emit({"type": "text_delta", "delta": delta})
            full_text = "".join(chunks).strip()
        else:
            response = llm.invoke(prompt, config={"callbacks": [tracker]})
            full_text = _extract_text(getattr(response, "content", response)).strip()
            if full_text:
                _emit({"type": "text_delta", "delta": full_text})
        usage = _accumulate_usage(tracker, model_name, state)
        step = usage["last_step_usage"]
        record_llm_cost(model_name, float(step.get("estimated_cost_usd", 0.0)))
        span.update(
            metadata={
                "input_tokens": step["input_tokens"],
                "cached_tokens": step["cached_tokens"],
                "output_tokens": step["output_tokens"],
                "reasoning_tokens": step["reasoning_tokens"],
                "estimated_cost_usd": step["estimated_cost_usd"],
            }
        )
    return full_text, usage


def _load_session(state: AnalystState, dsn: str | None) -> dict[str, Any]:
    conv_id = state.get("conversation_id") or str(uuid4())
    turn_id = state.get("turn_id") or str(uuid4())

    with psycopg.connect(resolve_dsn(dsn)) as conn:
        conn.execute(
            """
            INSERT INTO ai.conversations (conversation_id)
            VALUES (%s)
            ON CONFLICT (conversation_id) DO NOTHING;
            """,
            (conv_id,),
        )
        rows = conn.execute(
            """
            SELECT turn_index, user_message, answer_markdown, resolved_entities, effective_filters
            FROM ai.conversation_turns
            WHERE conversation_id = %s
              AND turn_state = 'completed'
            ORDER BY turn_index ASC;
            """,
            (conv_id,),
        ).fetchall()
        max_index_row = conn.execute(
            """
            SELECT COALESCE(MAX(turn_index), 0)
            FROM ai.conversation_turns
            WHERE conversation_id = %s AND turn_id <> %s;
            """,
            (conv_id, turn_id),
        ).fetchone()
        conn.commit()

    history: list[dict[str, str]] = []
    prior_entities: dict[str, list[dict[str, Any]]] = {"players": [], "teams": []}
    prior_filters: dict[str, Any] = {"stage": "all"}
    for _, user_msg, answer_md, entities_json, filters_json in rows[-6:]:
        history.append({"role": "user", "content": user_msg})
        history.append({"role": "assistant", "content": answer_md})
        if isinstance(entities_json, dict):
            prior_entities = {
                "players": list(entities_json.get("players", [])),
                "teams": list(entities_json.get("teams", [])),
            }
        if isinstance(filters_json, dict) and filters_json:
            prior_filters = dict(filters_json)

    next_index = state.get("turn_index") or ((int(max_index_row[0]) if max_index_row else 0) + 1)
    return {
        "conversation_id": conv_id,
        "turn_id": turn_id,
        "turn_index": next_index,
        "history": history,
        "resolved_entities": prior_entities,
        "effective_filters": prior_filters,
        "repair_attempts": 0,
        "sql_error": None,
        "generated_sql": None,
        "query_columns": [],
        "query_rows": [],
        "query_truncated": False,
        "clarification_message": None,
        "reasoning_steps": [],
        "datasets": [],
        "charts": [],
        "input_tokens": 0,
        "cached_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "estimated_cost_usd": 0.0,
        "last_step_usage": {},
    }


def _plan_and_resolve(
    state: AnalystState,
    llm: Any,
    dsn: str | None,
) -> dict[str, Any]:
    label = "Understanding question"
    _emit(
        {
            "type": "stage",
            "stage": "resolving_entities",
            "label": label,
            "detail": "Matching players, teams, and stage filters",
        }
    )
    planner = llm.with_structured_output(TurnPlan)
    prompt = (
        "You plan analytics queries for the 2022 FIFA World Cup dataset (64 matches, 32 teams).\n"
        "Extract any player or team names mentioned in the latest message, whether to reset prior entities, "
        "and whether a tournament stage filter is requested.\n"
        "Use intent='spatial_analysis' and populate spatial_tools when the user explicitly asks for a "
        "shot map, passing network, xG race/timeline for a match, or pitch/territory heatmap.\n"
        "Use intent='tactical_search' to find or replay matching possessions, such as fast counter-attacks "
        "ending in a shot, or plays similar to a specific goal. Set play_pattern_filter='From Counter' for "
        "counter-attacks. Set tactical_top_k=1 for singular/superlative requests (e.g. 'the quickest', "
        "'the highest xG', 'the best') or the requested count when given; otherwise leave tactical_top_k null. "
        "Set tactical_sort_by when ordering by speed ('duration_asc'/'duration_desc'), xG ('xg_desc'), or "
        "passes ('passes_desc'/'passes_asc'). For a goal reference, extract its scoring "
        "team, ordinal goal (e.g. '2nd goal') and match_stage_hint separately. Leave tactical_query empty for "
        "pure search by example, metric-sorted filter queries, or a filter-only follow-up. Use tactical_search again when the user refines "
        "prior tactical results, and preserve prior entities for these follow-ups.\n"
        "Use intent='comparison' for a head-to-head comparison of two named players or two named teams, "
        "including their shot maps. Use 'quantitative_sql' for other data questions and rankings.\n"
        "Mark intent='unanswerable' only if the question is unrelated to 2022 World Cup match/player/team data "
        "or asks for unsupported predictions/external facts.\n\n"
        f"Recent conversation:\n{_format_history(state.get('history', []))}\n\n"
        f"Prior resolved entities: {json.dumps(state.get('resolved_entities', {}))}\n"
        f"Prior effective filters: {json.dumps(state.get('effective_filters', {}))}\n\n"
        f"Current user message: {state['user_message']}"
    )
    with trace_span(
        "plan_and_resolve",
        metadata={
            "turn_id": state.get("turn_id"),
            "conversation_id": state.get("conversation_id"),
            "user_message": sanitize_user_text(state.get("user_message")),
        },
    ) as plan_span:
        plan, usage_updates = _invoke_tracked(
            planner, prompt, _resolve_model_name(llm), state, span_name="llm_plan_and_resolve"
        )
        plan_span.update(
            metadata={"planned_intent": plan.intent, "stage_filter": plan.stage_filter}
        )

    filters = dict(state.get("effective_filters") or {"stage": "all"})
    if plan.stage_filter != "keep":
        filters["stage"] = plan.stage_filter

    prior_tactical = filters.pop("tactical_search", None)

    if plan.intent == "unanswerable":
        detail = plan.reason or "Out of 2022 World Cup dataset scope."
        _emit(
            {
                "type": "stage_done",
                "stage": "resolving_entities",
                "label": label,
                "detail": detail,
            }
        )
        return {
            **usage_updates,
            "intent": "unanswerable",
            "status": "unanswerable",
            "effective_filters": filters,
            "reasoning_steps": _append_step(
                state,
                "plan_and_resolve",
                label,
                detail,
            ),
            "answer_markdown": plan.reason
            or "This question is outside the scope of the 2022 FIFA World Cup analytics dataset.",
        }

    prior_entities = state.get("resolved_entities") or {"players": [], "teams": []}
    players_out = [] if plan.reset_prior_entities else list(prior_entities.get("players", []))
    teams_out = [] if plan.reset_prior_entities else list(prior_entities.get("teams", []))

    ambiguous_lines: list[str] = []
    missing_names: list[str] = []

    for entity_type, id_key, name_key, queries, target_list in (
        ("player", "player_id", "player_name", plan.player_queries, players_out),
        ("team", "team_id", "team_name", plan.team_queries, teams_out),
    ):
        seen_ids = {item[id_key] for item in target_list}
        for q in queries:
            res = resolve_entity(q, entity_type, dsn=dsn)
            if res.status == "resolved":
                match = res.matches[0]
                if match[id_key] not in seen_ids:
                    target_list.append(match)
                    seen_ids.add(match[id_key])
            elif res.status == "ambiguous":
                opts = "; ".join(
                    f"{m[name_key]} ({m['team_name']})" if entity_type == "player" else m[name_key]
                    for m in res.matches
                )
                ambiguous_lines.append(f"{entity_type.capitalize()} '{q}' matches multiple {entity_type}s: {opts}")
            else:
                missing_names.append(f"{entity_type} '{q}'")

    resolved = {"players": players_out, "teams": teams_out}

    entity_summary = ", ".join(
        [*(p["player_name"] for p in players_out), *(t["team_name"] for t in teams_out)]
    )
    plan_detail = f"Entities: {entity_summary or 'none'} | Stage: {filters.get('stage', 'all')}"
    steps = _append_step(
        state,
        "plan_and_resolve",
        label,
        plan_detail,
    )
    _emit(
        {
            "type": "stage_done",
            "stage": "resolving_entities",
            "label": label,
            "detail": plan_detail,
        }
    )

    if ambiguous_lines:
        msg = "Please clarify which entity you mean:\n- " + "\n- ".join(ambiguous_lines)
        return {
            **usage_updates,
            "intent": "clarification",
            "status": "clarification",
            "resolved_entities": resolved,
            "effective_filters": filters,
            "reasoning_steps": steps,
            "clarification_message": msg,
            "answer_markdown": msg,
        }

    if missing_names:
        msg = (
            "Could not find " + ", ".join(missing_names) + " in the 2022 FIFA World Cup dataset."
        )
        return {
            **usage_updates,
            "intent": "unanswerable",
            "status": "unanswerable",
            "resolved_entities": resolved,
            "effective_filters": filters,
            "reasoning_steps": steps,
            "answer_markdown": msg,
        }

    head_to_head = plan.intent == "comparison" or bool(
        re.search(r"\b(compare|versus|vs\.?|head.to.head)\b", state["user_message"], re.IGNORECASE)
    )
    if plan.intent == "tactical_search":
        filters["tactical_search"] = tactical_context(plan, state["user_message"], prior_tactical)
        resolved_intent = "tactical_search"
    elif head_to_head and ((len(players_out) == 2 and not teams_out) or
                         (len(teams_out) == 2 and not players_out)):
        resolved_intent = "comparison"
    else:
        resolved_intent = (
            "spatial_analysis"
            if plan.intent == "spatial_analysis" and plan.spatial_tools
            else "quantitative_sql"
        )
    return {
        **usage_updates,
        "intent": resolved_intent,
        "spatial_tools": list(plan.spatial_tools),
        "match_stage_hint": plan.match_stage_hint,
        "resolved_entities": resolved,
        "effective_filters": filters,
        "reasoning_steps": steps,
    }


def _generate_sql(state: AnalystState, llm: Any) -> dict[str, Any]:
    attempt = int(state.get("repair_attempts", 0))
    retrying = bool(state.get("sql_error"))
    stage = f"retrying_query_{attempt}" if retrying else "generating_sql"
    label = "Retrying query" if retrying else "Generating query"
    _emit(
        {
            "type": "stage",
            "stage": stage,
            "label": label,
            "detail": "Repairing query" if retrying else "Drafting analytical query",
        }
    )
    sql_llm = llm.with_structured_output(SQLCandidate)
    schema_context = build_schema_context()
    pie_rule = (
        "- For the pie chart, return one row per mutually exclusive category with a text label and one "
        "nonnegative numeric value. Prefer raw counts and exclude subtotal and total rows.\n"
        if PIE_CHART_REQUEST.search(state["user_message"]) else ""
    )
    repair_note = ""
    if retrying:
        repair_note = (
            f"\nPrevious SQL failed with error:\n{state['sql_error']}\n"
            f"Previous SQL was:\n{state.get('generated_sql')}\n"
            "Fix the query while staying strictly read-only against approved analytics.* relations.\n"
        )

    prompt = (
        "Generate a single PostgreSQL SELECT query to answer the user's question.\n"
        "Rules:\n"
        "- Query ONLY approved analytics.* tables/views.\n"
        "- Use exact resolved player_id / team_id values when provided in Resolved Entities.\n"
        "- Apply effective_filters.stage: if 'knockout', filter stage_name <> 'Group Stage' (using player_match_stats, team_match_stats, v_shots, or v_passes); if 'group', filter stage_name = 'Group Stage'.\n"
        "- Include explicit ORDER BY for rankings and LIMIT <= 100.\n"
        "- For goals by half or period, count analytics.v_shots where is_goal, plus Own Goal For "
        "events (type_id = 25) from analytics.v_match_timeline. Scope timeline rows through edition match IDs "
        "from analytics.team_match_stats with DISTINCT or EXISTS. Never count Own Goal Against separately. "
        "Use period 1 for first half, 2 for second half, and 3–4 for extra time. Exclude period 5 unless "
        "the user explicitly asks about shootouts.\n"
        "- For match or knockout winners (including the Final): analytics.team_match_stats excludes penalty shootouts (period < 5), "
        "so a match decided on penalties has goals_for = goals_against. Never filter solely by goals_for > goals_against for knockout winners; "
        "compute shootout goals from analytics.v_shots (WHERE period = 5 AND is_goal) by (match_id, team_id), join for both team_id and opponent_team_id, "
        "and determine the winner by goals_for > goals_against OR (goals_for = goals_against AND COALESCE(pen_for, 0) > COALESCE(pen_against, 0)).\n"
        f"{pie_rule}"
        "- Do NOT query core.*, raw.*, or ai.*.\n\n"
        f"{schema_context}\n"
        f"Recent conversation:\n{_format_history(state.get('history', []))}\n\n"
        f"Resolved Entities: {json.dumps(state.get('resolved_entities', {}))}\n"
        f"Effective Filters: {json.dumps(state.get('effective_filters', {}))}\n"
        f"{repair_note}\n"
        f"User Question: {state['user_message']}"
    )
    with trace_span(
        "generate_sql",
        metadata={"repair_attempt": attempt, "retrying": retrying},
    ) as gen_span:
        candidate, usage_updates = _invoke_tracked(
            sql_llm, prompt, _resolve_model_name(llm), state, span_name="llm_generate_sql"
        )
        gen_span.update(metadata={"prompt_version": PROMPT_SCHEMA_VERSION})
    steps = _append_step(
        state,
        f"retry_query_{attempt}" if retrying else "generate_sql",
        label,
        candidate.reasoning,
    )
    _emit(
        {
            "type": "stage_done",
            "stage": stage,
            "label": label,
            "detail": candidate.reasoning,
            "generated_sql": candidate.sql,
        }
    )
    return {**usage_updates, "generated_sql": candidate.sql, "reasoning_steps": steps}


def _execute_sql(state: AnalystState, dsn: str | None) -> dict[str, Any]:
    sql_text = state.get("generated_sql") or ""
    attempt = int(state.get("repair_attempts", 0))
    stage = f"executing_sql_{attempt}" if attempt else "executing_sql"
    step = f"execute_sql_{attempt}" if attempt else "execute_sql"
    label = "Checking results"
    tool_call_id = f"sql_{state.get('turn_id', 'turn')}_{attempt + 1}"
    _emit(
        {
            "type": "stage",
            "stage": stage,
            "label": label,
            "detail": "Running read-only query",
        }
    )
    _emit(
        {
            "type": "tool_start",
            "toolCallId": tool_call_id,
            "toolName": "sql_query",
            "args": {"sql": sql_text, "rowCount": 0, "truncated": False},
        }
    )
    with trace_span("execute_sql", metadata={"repair_attempt": attempt}) as exec_span:
        try:
            result = execute_readonly_sql(sql_text, dsn=dsn)
            exec_span.update(
                metadata={
                    "validation_outcome": "ok",
                    "row_count": result.row_count,
                    "truncated": result.truncated,
                }
            )
            record_sql_outcome("ok", "none")
            detail = f"Returned {result.row_count} row(s)" + (
                " (truncated at 100)" if result.truncated else ""
            )
            steps = _append_step(state, step, label, detail)
            _emit(
                {
                    "type": "tool_result",
                    "toolCallId": tool_call_id,
                    "toolName": "sql_query",
                    "args": {
                        "sql": result.sql,
                        "rowCount": result.row_count,
                        "truncated": result.truncated,
                    },
                    "result": {"rowCount": result.row_count, "truncated": result.truncated},
                    "isError": False,
                }
            )
            _emit(
                {
                    "type": "stage_done",
                    "stage": stage,
                    "label": label,
                    "detail": detail,
                }
            )
            return {
                "generated_sql": result.sql,
                "query_columns": result.columns,
                "query_rows": result.rows,
                "query_truncated": result.truncated,
                "sql_error": None,
                "reasoning_steps": steps,
            }
        except (SQLValidationError, psycopg.Error) as exc:
            error_category = classify_sql_error(str(exc))
            exec_span.update(
                metadata={
                    "validation_outcome": "rejected" if isinstance(exc, SQLValidationError) else "error",
                    "error_category": error_category,
                }
            )
            record_sql_outcome(
                "rejected" if isinstance(exc, SQLValidationError) else "error",
                error_category,
            )
            record_sql_repair()
            steps = _append_step(state, step, label, str(exc))
            _emit(
                {
                    "type": "tool_result",
                    "toolCallId": tool_call_id,
                    "toolName": "sql_query",
                    "args": {"sql": sql_text, "rowCount": 0, "truncated": False},
                    "result": {"error": str(exc)},
                    "isError": True,
                }
            )
            _emit(
                {
                    "type": "stage_done",
                    "stage": stage,
                    "label": label,
                    "detail": str(exc),
                }
            )
            return {
                "sql_error": str(exc),
                "repair_attempts": attempt + 1,
                "reasoning_steps": steps,
            }


def _handle_failure(state: AnalystState) -> dict[str, Any]:
    err = state.get("sql_error") or "Unable to execute a valid analytical query."
    return {
        "status": "unanswerable",
        "answer_markdown": (
            "I couldn't produce a valid query for that request after multiple attempts. "
            f"Diagnostic: {err}"
        ),
    }


def _resolve_match_id_for_spatial(
    teams: list[dict[str, Any]],
    stage_hint: str | None,
    dsn: str | None,
) -> int | None:
    """Resolve a match_id from resolved teams and optional stage hint."""
    if not teams:
        return None
    params: dict[str, Any] = {"team_id": teams[0]["team_id"]}
    clauses = ["team_id = %(team_id)s"]
    if len(teams) >= 2:
        params["opp_id"] = teams[1]["team_id"]
        clauses.append("opponent_team_id = %(opp_id)s")
    if stage_hint:
        params["stage_name"] = stage_hint
        clauses.append("stage_name ILIKE %(stage_name)s")
    where_sql = " AND ".join(clauses)
    res = execute_readonly_sql(
        f"""
        SELECT match_id
        FROM analytics.team_match_stats
        WHERE {where_sql}
        ORDER BY match_date DESC
        LIMIT 1
        """,
        params=params,
        dsn=dsn,
        max_rows=1,
    )
    if not res.rows:
        return None
    return int(res.rows[0]["match_id"])


def _run_spatial_tools(state: AnalystState, dsn: str | None) -> dict[str, Any]:
    """Execute deterministic spatial/match-flow tools selected by TurnPlan."""
    label = "Computing spatial analytics"
    tools = list(state.get("spatial_tools") or [])
    _emit(
        {
            "type": "stage",
            "stage": "running_spatial_tools",
            "label": label,
            "detail": ", ".join(tools),
        }
    )

    entities = state.get("resolved_entities") or {}
    players = list(entities.get("players", []))
    teams = list(entities.get("teams", []))
    stage_filter = str((state.get("effective_filters") or {}).get("stage", "all"))
    stage_hint = state.get("match_stage_hint")

    player_id = int(players[0]["player_id"]) if players else None
    team_id = int(teams[0]["team_id"]) if teams else None
    if team_id is None and players:
        team_id = int(players[0]["team_id"])
    match_id = _resolve_match_id_for_spatial(teams, stage_hint, dsn) if (teams and (stage_hint or len(teams) >= 2 or "pass_network" in tools or "xg_race" in tools)) else None

    datasets: list[DatasetSpec] = []
    charts: list[ChartSpec] = []

    for idx, tool_name in enumerate(tools[:3]):
        if tool_name == "shot_map":
            ds, ch = generate_shot_map(
                match_id=match_id,
                team_id=None if (match_id and len(teams) >= 2) else team_id,
                player_id=player_id,
                stage_filter=stage_filter,
                dataset_id=f"shot_map_{idx + 1:03d}",
                dsn=dsn,
            )
            ch.id = f"chart_{idx + 1:03d}"
            datasets.append(ds)
            charts.append(ch)
        elif tool_name == "pass_network" and match_id and team_id:
            net_datasets, ch = generate_pass_network(
                match_id=match_id,
                team_id=team_id,
                dsn=dsn,
            )
            ch.id = f"chart_{idx + 1:03d}"
            datasets.extend(net_datasets)
            charts.append(ch)
        elif tool_name == "xg_race" and match_id:
            ds, ch = generate_xg_race(match_id=match_id, dsn=dsn)
            ch.id = f"chart_{idx + 1:03d}"
            datasets.append(ds)
            charts.append(ch)
        elif tool_name == "pitch_heatmap":
            ds, ch = generate_pitch_heatmap(
                match_id=match_id,
                team_id=team_id,
                player_id=player_id,
                stage_filter=stage_filter,
                dsn=dsn,
            )
            ch.id = f"chart_{idx + 1:03d}"
            datasets.append(ds)
            charts.append(ch)

    if len(charts) >= 2:
        for ch in charts[:2]:
            ch.layout = "half"

    primary_ds = datasets[0] if datasets else None
    detail = f"Built {len(charts)} spatial visual(s)"
    _emit({"type": "stage_done", "stage": "running_spatial_tools", "label": label, "detail": detail})
    steps = _append_step(state, "run_spatial_tools", label, detail)
    return {
        "tool_datasets": [ds.model_dump() for ds in datasets],
        "tool_charts": [ch.model_dump() for ch in charts],
        "query_columns": [c.key for c in primary_ds.columns] if primary_ds else [],
        "query_rows": list(primary_ds.rows[:60]) if primary_ds else [],
        "generated_sql": primary_ds.provenance.generated_sql if primary_ds else None,
        "reasoning_steps": steps,
    }


def _goal_ordinal(hint: str) -> int | None:
    word = re.search(r"\b(first|second|third|fourth|fifth|[1-9][0-9]?(?:st|nd|rd|th))\s+goal\b", hint.lower())
    if not word:
        return None
    token = word[1]
    if token[0].isdigit():
        return int(token[:-2])
    return ("first", "second", "third", "fourth", "fifth").index(token) + 1


def _tactical_span():
    return trace_span("run_tactical_search", as_type="span")


def _run_tactical_search(state: AnalystState, dsn: str | None) -> dict[str, Any]:
    stage = "run_tactical_search"
    label = "Searching tactical sequences"
    _emit({"type": "stage", "stage": stage, "label": label})
    effective = dict(state["effective_filters"])
    context = dict(effective["tactical_search"])
    entities = state["resolved_entities"]
    teams = entities.get("teams", [])
    players = entities.get("players", [])
    reference_uid = context.get("reference_possession_uid")
    hint = context.get("reference_shot_hint")
    has_reference = bool(reference_uid or hint)
    try:
        if hint and not reference_uid:
            stage_hint = context.get("reference_stage")
            ordinal = _goal_ordinal(hint)
            match_id = _resolve_match_id_for_spatial(teams, stage_hint, dsn) if stage_hint or len(teams) >= 2 else None
            if not (teams and ordinal and match_id):
                raise SequenceNotFound("Please specify the scoring team, goal number, and match for the reference play.")
            reference_uid = resolve_goal_reference(match_id, teams[0]["team_id"], ordinal, dsn=dsn)
            context["reference_possession_uid"] = reference_uid

        outcome = context.get("outcome")
        filters = SequenceFilters(
            # The scoring team identifies the example independently of the search cohort.
            team_id=teams[0]["team_id"] if len(teams) == 1 and not has_reference else None,
            involved_player_ids=[player["player_id"] for player in players] if not has_reference else [],
            stage_name=context.get("stage_name") or effective.get("stage"),
            play_pattern=context.get("play_pattern"),
            ended_in_shot=True if outcome == "shot" else None,
            ended_in_goal=True if outcome == "goal" else None,
        )
        query = context.get("query")
        top_k = int(context.get("top_k") or 5)
        sort_by = context.get("sort_by") or "relevance"
        with _tactical_span() as span:
            result = search_tactical_sequences(
                query[:2048] if query else None, filters, reference_uid, top_k=top_k, sort_by=sort_by, dsn=dsn,
            )
            if span is not None:
                span.update(metadata={
                    "search_mode": result.search_mode, "cache_hit": result.cache_hit,
                    "model_version": result.model_version, "effective_filters": filters.model_dump(exclude_none=True),
                    "top_k": top_k, "sort_by": sort_by, "result_count": len(result.datasets[0].rows),
                })
    except SequenceNotFound as exc:
        _emit({"type": "stage_done", "stage": stage, "label": label, "detail": str(exc)})
        return {"status": "clarification", "answer_markdown": str(exc)}
    except psycopg.Error:
        detail = "The tactical sequence index is currently unavailable."
        _emit({"type": "stage_done", "stage": stage, "label": label, "detail": detail})
        return {"status": "unanswerable", "answer_markdown": detail}

    summary = result.datasets[0]
    detail = f"{len(summary.rows)} matching possessions"
    _emit({"type": "stage_done", "stage": stage, "label": label, "detail": detail})
    return {
        "effective_filters": {**effective, "tactical_search": context},
        "sequence_scope_note": result.scope_note,
        "tool_datasets": [dataset.model_dump() for dataset in result.datasets],
        "tool_charts": [chart.model_dump() for chart in result.charts],
        "query_columns": [column.key for column in summary.columns],
        "query_rows": summary.rows,
        "reasoning_steps": _append_step(state, stage, label, detail),
        "status": "partial" if result.search_mode == "fts_fallback" else "answered",
    }


_SORT_LEAD_INS = {
    "duration_asc": "quickest",
    "duration_desc": "longest",
    "xg_desc": "highest-xG",
    "passes_desc": "longest passing",
    "passes_asc": "shortest passing",
}
_PATTERN_NOUNS = {
    "From Counter": "counter-attack",
    "From Corner": "corner sequence",
    "From Free Kick": "free-kick sequence",
    "From Throw In": "throw-in sequence",
    "From Goal Kick": "goal-kick sequence",
    "From Kick Off": "kick-off sequence",
}


def _format_shot_summary(shots: list[dict[str, Any]]) -> str:
    if not shots:
        return ""
    marks = ", ".join(
        f"{shot['minute']}:{shot['second']:02d} ({shot['xg']:.2f} xG"
        + (f", {shot['player_name']}" if shot.get("player_name") else "")
        + ")"
        for shot in shots
    )
    return f"ending with a shot at {marks}" if len(shots) == 1 else f"ending with shots at {marks}"


def _tactical_answer(datasets: list[DatasetSpec], scope_note: str, sort_by: str = "relevance") -> str:
    summary, events = datasets
    if not summary.rows:
        return "No possessions matched the search and filters."

    shots_by_uid: dict[str, list[dict[str, Any]]] = {}
    for event in events.rows:
        if event["type_name"] == "Shot" and event["xg"] is not None and event["is_possession_team"]:
            shots_by_uid.setdefault(event["possession_uid"], []).append(event)

    # Single-result answers (e.g. superlative queries) read as direct prose rather than a numbered list.
    if len(summary.rows) == 1 and sort_by in _SORT_LEAD_INS:
        row = summary.rows[0]
        start = f"{row['minute']}:{row['second']:02d}"
        noun = _PATTERN_NOUNS.get(row.get("play_pattern"), "sequence")
        lead = f"The {_SORT_LEAD_INS[sort_by]} {noun} by **{row['team_name']}**"
        timing = f"starting at **{start}**"
        if row.get("duration_sec") is not None:
            timing += f" and lasting **{row['duration_sec']:.1f}s**"
        if row.get("pass_count") is not None:
            passes = int(row["pass_count"])
            timing += f" ({passes} {'pass' if passes == 1 else 'passes'})"
        shot_part = _format_shot_summary(shots_by_uid.get(row["possession_uid"], []))
        sentence = f"{lead} was in **{row['match_label']}** ({row['stage_name']}), {timing}"
        sentence += f", {shot_part}." if shot_part else "."
        return f"{sentence}\n\n{scope_note}" if "Semantic encoder unavailable" in scope_note else sentence

    lines = []
    for row in summary.rows:
        start = f"{row['minute']}:{row['second']:02d}"
        shots = shots_by_uid.get(row["possession_uid"], [])
        detail = f"{row['team_name']} in {row['match_label']} ({row['stage_name']}), starting at **{start}**"
        if row.get("duration_sec") is not None:
            detail += f" ({row['duration_sec']:.1f}s)"
        detail += "."
        if shots:
            marks = ", ".join(
                f"{shot['minute']}:{shot['second']:02d} ({shot['xg']:.2f} xG)" for shot in shots
            )
            detail += f" Shot at {marks}." if len(shots) == 1 else f" Shots at {marks}."
        lines.append(f"{row['rank']}. {detail}")
    matched = "\n".join(lines)
    return f"{matched}\n\n{scope_note}" if sort_by == "relevance" or "Semantic encoder unavailable" in scope_note else matched


def _plan_visuals_with_retry(
    llm: Any,
    state: AnalystState,
    datasets: list[DatasetSpec],
    fallback_charts: list[ChartSpec],
) -> tuple[list[ChartSpec], dict[str, Any]]:
    """Use structured VisualPlan output to pick polished charts, with 1 validation retry."""
    explicit_format = bool(VISUAL_FORMAT_REQUEST.search(state["user_message"]))
    if not datasets or (not fallback_charts and not explicit_format):
        return fallback_charts, {}

    # Single-row scalar queries deterministically use the validated KPI card without an extra LLM call.
    if not explicit_format and len(fallback_charts) == 1 and fallback_charts[0].type == "kpi_card":
        return fallback_charts, {}

    try:
        planner = llm.with_structured_output(VisualPlan)
    except (AssertionError, AttributeError, NotImplementedError):
        return fallback_charts, {}

    summaries = [summarize_dataset_for_planner(ds) for ds in datasets]
    base_prompt = (
        "Choose up to 2 charts using ONLY the dataset columns below.\n"
        "Chart type guidelines:\n"
        "- kpi_card: single-value / single-stat queries (1 row, e.g. total goals, tournament average, a single leader or team metric). Set y_key to the primary numeric column.\n"
        "- bar_chart: rankings/comparisons; ALWAYS set x_key to the category/label column and y_key to the numeric metric column "
        "(even when orientation='horizontal'). Set orientation='horizontal' when >5 rows or comparing player/team names, "
        "variant='lollipop' for clean per-90 rate comparisons, and highlight_values for queried entities.\n"
        "- quadrant_scatter: comparing 2 rate/xG metrics (set x_key, y_key, label_key, optional size_key, and mean reference_lines).\n"
        "- pizza_chart: player percentile/per-90 profiles (1-3 players, >=3 value_keys, category_key).\n"
        "- line_chart / timeline: match dates or minute-by-minute progression.\n"
        "- heatmap_matrix: 2D categorical breakdowns (x_key, y_key, color_key).\n"
        "- pie_chart: ONLY for part-to-whole shares (e.g. goals by half).\n"
        "- table: when raw multi-column lookup is clearer than a chart.\n"
        "Set title to a clean, descriptive figure name (noun phrase describing what is plotted, e.g. 'Top 10 Goal Scorers' or 'Goals Scored by Team'—never an editorial headline or winner statement like 'Mbappé Leads...'), "
        "and leave subtitle empty/null (no footnotes).\n\n"
        f"User Question: {state['user_message']}\n"
        f"Dataset Summaries: {json.dumps(summaries)}\n"
    )

    with trace_span(
        "validate_charts",
        metadata={"dataset_count": len(datasets), "fallback_count": len(fallback_charts)},
    ) as chart_span:
        usage_updates: dict[str, Any] = {}
        last_err: str | None = None
        for attempt in range(2):
            prompt = (
                base_prompt
                if last_err is None
                else f"{base_prompt}\nPrevious VisualPlan failed validation: {last_err}\nFix the column keys and try again."
            )
            try:
                plan, usage_updates = _invoke_tracked(
                    planner,
                    prompt,
                    _resolve_model_name(llm),
                    state,
                    span_name="llm_plan_visuals",
                )
                validated = validate_charts_against_datasets(list(plan.charts), datasets)
                # Enforce clean figure titles with no footnotes regardless of LLM output.
                cleaned = [ch.model_copy(update={"subtitle": None}) for ch in validated]
                chart_span.update(metadata={"retry_count": attempt, "chart_count": len(cleaned)})
                return cleaned or (fallback_charts if explicit_format else []), usage_updates
            except ChartValidationError as exc:
                last_err = str(exc)
                chart_span.update(metadata={"retry_count": attempt + 1, "validation_error": last_err})
            except (AssertionError, AttributeError, NotImplementedError, ValueError) as exc:
                chart_span.update(metadata={"retry_count": attempt, "validation_error": type(exc).__name__})
                return fallback_charts, usage_updates
        return fallback_charts, usage_updates


def _synthesize_answer(state: AnalystState, llm: Any) -> dict[str, Any]:
    rows = state.get("query_rows", [])
    tool_datasets = state.get("tool_datasets") or []
    tool_charts = state.get("tool_charts") or []
    planner_usage: dict[str, Any] = {}

    if tool_datasets and tool_charts:
        datasets = [DatasetSpec.model_validate(d) for d in tool_datasets]
        charts = [ChartSpec.model_validate(c) for c in tool_charts]
    else:
        datasets, fallback_charts = build_visual_payload(
            list(state.get("query_columns", [])),
            list(rows),
            title=state["user_message"][:80],
            generated_sql=state.get("generated_sql"),
            truncated=bool(state.get("query_truncated")),
            prefer_pie=bool(PIE_CHART_REQUEST.search(state["user_message"])),
        )
        charts, planner_usage = _plan_visuals_with_retry(llm, state, datasets, fallback_charts)
    steps = list(state.get("reasoning_steps", []))
    visualization = {
        "stage": "prepare_visualization",
        "label": "Preparing visualization",
        "detail": "",
    }
    if charts and datasets:
        _emit({"type": "stage", **visualization})
    serialized_datasets = [ds.model_dump() for ds in datasets]
    serialized_charts = [ch.model_dump() for ch in charts]
    if serialized_charts and serialized_datasets:
        _emit(
            {
                "type": "visuals",
                "datasets": serialized_datasets,
                "charts": serialized_charts,
            }
        )
        _emit({"type": "stage_done", **visualization})
        steps.append({"step": visualization["stage"], "label": visualization["label"], "detail": ""})

    writing = {"stage": "write_answer", "label": "Writing answer", "detail": ""}
    _emit({"type": "stage", **writing})
    _emit({"type": "answer_start"})

    scope_note = state.get("sequence_scope_note")
    if scope_note:
        sort_by = ((state.get("effective_filters") or {}).get("tactical_search") or {}).get("sort_by", "relevance")
        answer_text = _tactical_answer(datasets, scope_note, sort_by=sort_by)
        _emit({"type": "text_delta", "delta": answer_text})
        _emit({"type": "stage_done", **writing})
        steps.append({"step": writing["stage"], "label": writing["label"], "detail": ""})
        return {
            "status": state["status"],
            "answer_markdown": answer_text,
            "reasoning_steps": steps,
            "datasets": serialized_datasets,
            "charts": serialized_charts,
        }

    truncation_note = (
        "Note: Result set was truncated at 100 rows." if state.get("query_truncated") else ""
    )
    stage = (state.get("effective_filters") or {}).get("stage", "all")
    stage_line = f"Active Stage Filter: {stage}\n" if stage != "all" else ""
    stage_rule = (
        f"Mention that results are filtered to the {stage} stage. "
        if stage != "all"
        else "Do NOT mention stage filters or say 'all stages' / 'no stage filter'. "
    )
    chart_rule = (
        "The app is displaying the visualization. Write a short takeaway in prose. "
        "Do not draw another chart or reproduce it as Mermaid, code, or a Markdown table.\n"
        if serialized_charts
        else ""
    )
    prompt = (
        "Answer the user's question directly and concisely in Markdown using ONLY the SQL query results below.\n"
        f"{chart_rule}"
        f"Cite exact numbers directly without meta-commentary. {stage_rule}"
        "State clearly if 0 rows matched.\n\n"
        f"User Question: {state['user_message']}\n"
        f"{stage_line}"
        f"Executed SQL:\n```sql\n{state.get('generated_sql')}\n```\n"
        f"Columns: {json.dumps(state.get('query_columns', []))}\n"
        f"Rows ({len(rows)}): {json.dumps(rows)}\n"
        f"{truncation_note}"
    )
    merged_state = {**state, **planner_usage} if planner_usage else state
    answer_text, usage_updates = _stream_tracked(llm, prompt, _resolve_model_name(llm), merged_state)
    _emit({"type": "stage_done", **writing})
    steps.append({"step": writing["stage"], "label": writing["label"], "detail": ""})
    return {
        **usage_updates,
        "status": "answered",
        "answer_markdown": answer_text,
        "reasoning_steps": steps,
        "datasets": serialized_datasets,
        "charts": serialized_charts,
    }


def _save_turn(state: AnalystState, dsn: str | None) -> dict[str, Any]:
    with psycopg.connect(resolve_dsn(dsn)) as conn:
        # Upsert lets pre-reserved API in_flight rows transition atomically to completed.
        conn.execute(
            """
            INSERT INTO ai.conversation_turns (
                turn_id, conversation_id, client_turn_id, turn_index, user_message,
                status, turn_state, resolved_entities, effective_filters, generated_sql,
                result_rows, answer_markdown, error_message, model_name, input_tokens,
                cached_tokens, output_tokens, reasoning_tokens, estimated_cost_usd,
                reasoning_steps, datasets, charts, updated_at
            ) VALUES (
                %s, %s, %s, %s, %s,
                %s, 'completed', %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, now()
            )
            ON CONFLICT (turn_id) DO UPDATE SET
                status = EXCLUDED.status,
                turn_state = 'completed',
                resolved_entities = EXCLUDED.resolved_entities,
                effective_filters = EXCLUDED.effective_filters,
                generated_sql = EXCLUDED.generated_sql,
                result_rows = EXCLUDED.result_rows,
                answer_markdown = EXCLUDED.answer_markdown,
                error_message = EXCLUDED.error_message,
                model_name = EXCLUDED.model_name,
                input_tokens = EXCLUDED.input_tokens,
                cached_tokens = EXCLUDED.cached_tokens,
                output_tokens = EXCLUDED.output_tokens,
                reasoning_tokens = EXCLUDED.reasoning_tokens,
                estimated_cost_usd = EXCLUDED.estimated_cost_usd,
                reasoning_steps = EXCLUDED.reasoning_steps,
                datasets = EXCLUDED.datasets,
                charts = EXCLUDED.charts,
                updated_at = now();
            """,
            (
                state["turn_id"],
                state["conversation_id"],
                state.get("client_turn_id"),
                state["turn_index"],
                state["user_message"],
                state["status"],
                Jsonb(state.get("resolved_entities") or {}),
                Jsonb(state.get("effective_filters") or {}),
                state.get("generated_sql"),
                Jsonb(state.get("query_rows")) if state.get("query_rows") is not None else None,
                state["answer_markdown"],
                state.get("sql_error"),
                state.get("model_name"),
                int(state.get("input_tokens", 0)),
                int(state.get("cached_tokens", 0)),
                int(state.get("output_tokens", 0)),
                int(state.get("reasoning_tokens", 0)),
                float(state.get("estimated_cost_usd", 0.0)),
                Jsonb(state.get("reasoning_steps") or []),
                Jsonb(state.get("datasets") or []),
                Jsonb(state.get("charts") or []),
            ),
        )
        conn.execute(
            "UPDATE ai.conversations SET updated_at = now() WHERE conversation_id = %s;",
            (state["conversation_id"],),
        )
        conn.commit()
    return {}


def _route_after_plan(state: AnalystState) -> str:
    if state.get("intent") == "tactical_search":
        return "run_tactical_search"
    if state.get("intent") == "comparison":
        return "run_comparison"
    if state.get("intent") == "spatial_analysis":
        return "run_spatial_tools"
    if state.get("intent") == "quantitative_sql":
        return "generate_sql"
    return "save_turn"


def _route_after_execute(state: AnalystState) -> str:
    if not state.get("sql_error"):
        return "synthesize_answer"
    if int(state.get("repair_attempts", 0)) <= MAX_REPAIR_ATTEMPTS:
        return "generate_sql"
    return "handle_failure"


class _TracedGraph:
    """Wrap a compiled LangGraph to open a fail-open root span per turn."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def _turn_meta(self, state: dict[str, Any]) -> dict[str, Any]:
        return {
            "turn_id": state.get("turn_id"),
            "conversation_id": state.get("conversation_id"),
            "user_message": sanitize_user_text(state.get("user_message")),
        }

    def _finalize(self, span: Any, result: Any, started: float) -> None:
        elapsed_s = perf_counter() - started
        if isinstance(result, dict):
            intent = str(result.get("intent") or "unknown")
            status = str(result.get("status") or "unknown")
            span.update(
                metadata={
                    "intent": intent,
                    "status": status,
                    "effective_filters": result.get("effective_filters") or {},
                    "repair_attempts": int(result.get("repair_attempts", 0)),
                    "estimated_cost_usd": float(result.get("estimated_cost_usd", 0.0)),
                }
            )
            record_turn_metrics(intent, status, elapsed_s)

    def invoke(self, input_state: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        started = perf_counter()
        with trace_span("analyst_turn", metadata=self._turn_meta(input_state)) as span:
            result = self._inner.invoke(input_state, *args, **kwargs)
            self._finalize(span, result, started)
            return result

    def stream(self, input_state: dict[str, Any], *args: Any, **kwargs: Any):
        started = perf_counter()
        with trace_span("analyst_turn", metadata=self._turn_meta(input_state)) as span:
            last_values: dict[str, Any] | None = None
            for chunk in self._inner.stream(input_state, *args, **kwargs):
                if isinstance(chunk, dict):
                    last_values = chunk
                elif isinstance(chunk, tuple) and len(chunk) == 2 and chunk[0] == "values" and isinstance(chunk[1], dict):
                    last_values = chunk[1]
                yield chunk
            if last_values is not None:
                self._finalize(span, last_values, started)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _traced_spatial(state: AnalystState, dsn: str | None) -> dict[str, Any]:
    with trace_span("run_spatial_tools", metadata={"tools": list(state.get("spatial_tools") or [])}) as span:
        out = _run_spatial_tools(state, dsn)
        chart_count = len(out.get("tool_charts") or [])
        span.update(metadata={"chart_count": chart_count})
        record_tool_invocation("spatial", "ok" if chart_count else "empty")
        return out


def _traced_comparison(state: AnalystState, dsn: str | None) -> dict[str, Any]:
    with trace_span("run_comparison") as span:
        out = run_comparison_tool(state, dsn)
        status = str(out.get("status") or "ok")
        span.update(metadata={"status": status})
        record_tool_invocation("comparison", status)
        return out


def _traced_tactical(state: AnalystState, dsn: str | None) -> dict[str, Any]:
    out = _run_tactical_search(state, dsn)
    record_tool_invocation("search_sequences", str(out.get("status") or "ok"))
    return out


def build_analyst_graph(llm: Any | None = None, dsn: str | None = None) -> Any:
    """Compile and return the LangGraph conversational SQL analyst."""
    model = llm if llm is not None else create_default_llm()

    graph = StateGraph(AnalystState)
    graph.add_node("load_session", lambda s: _load_session(s, dsn))
    graph.add_node("plan_and_resolve", lambda s: _plan_and_resolve(s, model, dsn))
    graph.add_node("run_tactical_search", lambda s: _traced_tactical(s, dsn))
    graph.add_node("run_spatial_tools", lambda s: _traced_spatial(s, dsn))
    graph.add_node("run_comparison", lambda s: _traced_comparison(s, dsn))
    graph.add_node("generate_sql", lambda s: _generate_sql(s, model))
    graph.add_node("execute_sql", lambda s: _execute_sql(s, dsn))
    graph.add_node("handle_failure", _handle_failure)
    graph.add_node("synthesize_answer", lambda s: _synthesize_answer(s, model))
    graph.add_node("save_turn", lambda s: _save_turn(s, dsn))

    graph.add_edge(START, "load_session")
    graph.add_edge("load_session", "plan_and_resolve")
    graph.add_conditional_edges(
        "plan_and_resolve",
        _route_after_plan,
        {
            "run_tactical_search": "run_tactical_search",
            "run_spatial_tools": "run_spatial_tools",
            "run_comparison": "run_comparison",
            "generate_sql": "generate_sql",
            "save_turn": "save_turn",
        },
    )
    graph.add_edge("run_spatial_tools", "synthesize_answer")
    graph.add_conditional_edges(
        "run_tactical_search",
        lambda s: "synthesize_answer" if s.get("sequence_scope_note") else "save_turn",
        {"save_turn": "save_turn", "synthesize_answer": "synthesize_answer"},
    )
    graph.add_conditional_edges(
        "run_comparison",
        lambda s: "save_turn" if s.get("status") == "unanswerable" else "synthesize_answer",
        {"save_turn": "save_turn", "synthesize_answer": "synthesize_answer"},
    )
    graph.add_edge("generate_sql", "execute_sql")
    graph.add_conditional_edges(
        "execute_sql",
        _route_after_execute,
        {
            "synthesize_answer": "synthesize_answer",
            "generate_sql": "generate_sql",
            "handle_failure": "handle_failure",
        },
    )
    graph.add_edge("synthesize_answer", "save_turn")
    graph.add_edge("handle_failure", "save_turn")
    graph.add_edge("save_turn", END)
    return _TracedGraph(graph.compile())
