"""LangGraph workflow for the Phase 2 conversational SQL analyst."""

import json
import re
from typing import Any, Literal
from uuid import uuid4

from langchain_openai import ChatOpenAI
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from backend.agents.cost import TokenCostTracker, estimate_cost_usd
from backend.agents.state import AnalystState
from backend.api.visuals import build_visual_payload
from backend.sql.executor import execute_readonly_sql
from backend.sql.schema_context import build_schema_context
from backend.sql.validator import SQLValidationError
from backend.tools.resolve_entity import resolve_entity
from data.ingestion.db import resolve_dsn, resolve_env


MAX_REPAIR_ATTEMPTS = 2

PIE_CHART_REQUEST = re.compile(r"\bpie[\s-]+chart\b", re.IGNORECASE)
DEFAULT_MODEL = "gpt-6-luna"


class TurnPlan(BaseModel):
    intent: Literal["quantitative_sql", "clarification", "unanswerable"] = Field(
        description="Use quantitative_sql for 2022 World Cup data questions; unanswerable if out of scope."
    )
    player_queries: list[str] = Field(
        default_factory=list,
        description="Player names or surnames mentioned in the current message.",
    )
    team_queries: list[str] = Field(
        default_factory=list,
        description="National team names mentioned in the current message.",
    )
    reset_prior_entities: bool = Field(
        default=False,
        description="True if the user is switching to a new subject; False if refining prior entities.",
    )
    stage_filter: Literal["keep", "all", "group", "knockout"] = Field(
        default="keep",
        description="Stage scope requested by the user; 'keep' preserves prior turn filter.",
    )
    reason: str | None = Field(
        default=None,
        description="Brief explanation when intent is clarification or unanswerable.",
    )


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
) -> tuple[Any, dict[str, Any]]:
    tracker = TokenCostTracker(model_name=model_name)
    result = runnable.invoke(prompt, config={"callbacks": [tracker]})
    return result, _accumulate_usage(tracker, model_name, state)


def _stream_tracked(
    llm: Any,
    prompt: str,
    model_name: str,
    state: AnalystState,
) -> tuple[str, dict[str, Any]]:
    tracker = TokenCostTracker(model_name=model_name)
    chunks: list[str] = []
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
    return full_text, _accumulate_usage(tracker, model_name, state)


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
        "Mark intent='unanswerable' only if the question is unrelated to 2022 World Cup match/player/team data "
        "or asks for unsupported predictions/external facts.\n\n"
        f"Recent conversation:\n{_format_history(state.get('history', []))}\n\n"
        f"Prior resolved entities: {json.dumps(state.get('resolved_entities', {}))}\n"
        f"Prior effective filters: {json.dumps(state.get('effective_filters', {}))}\n\n"
        f"Current user message: {state['user_message']}"
    )
    plan, usage_updates = _invoke_tracked(planner, prompt, _resolve_model_name(llm), state)

    filters = dict(state.get("effective_filters") or {"stage": "all"})
    if plan.stage_filter != "keep":
        filters["stage"] = plan.stage_filter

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

    return {
        **usage_updates,
        "intent": "quantitative_sql",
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
        f"{pie_rule}"
        "- Do NOT query core.*, raw.*, or ai.*.\n\n"
        f"{schema_context}\n"
        f"Recent conversation:\n{_format_history(state.get('history', []))}\n\n"
        f"Resolved Entities: {json.dumps(state.get('resolved_entities', {}))}\n"
        f"Effective Filters: {json.dumps(state.get('effective_filters', {}))}\n"
        f"{repair_note}\n"
        f"User Question: {state['user_message']}"
    )
    candidate, usage_updates = _invoke_tracked(sql_llm, prompt, _resolve_model_name(llm), state)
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
    try:
        result = execute_readonly_sql(sql_text, dsn=dsn)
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


def _synthesize_answer(state: AnalystState, llm: Any) -> dict[str, Any]:
    rows = state.get("query_rows", [])
    datasets, charts = build_visual_payload(
        list(state.get("query_columns", [])),
        list(rows),
        title=state["user_message"][:80],
        generated_sql=state.get("generated_sql"),
        truncated=bool(state.get("query_truncated")),
        prefer_pie=bool(PIE_CHART_REQUEST.search(state["user_message"])),
    )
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
    answer_text, usage_updates = _stream_tracked(llm, prompt, _resolve_model_name(llm), state)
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
    if state.get("intent") == "quantitative_sql":
        return "generate_sql"
    return "save_turn"


def _route_after_execute(state: AnalystState) -> str:
    if not state.get("sql_error"):
        return "synthesize_answer"
    if int(state.get("repair_attempts", 0)) <= MAX_REPAIR_ATTEMPTS:
        return "generate_sql"
    return "handle_failure"


def build_analyst_graph(llm: Any | None = None, dsn: str | None = None) -> Any:
    """Compile and return the LangGraph conversational SQL analyst."""
    model = llm if llm is not None else create_default_llm()

    graph = StateGraph(AnalystState)
    graph.add_node("load_session", lambda s: _load_session(s, dsn))
    graph.add_node("plan_and_resolve", lambda s: _plan_and_resolve(s, model, dsn))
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
        {"generate_sql": "generate_sql", "save_turn": "save_turn"},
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
    return graph.compile()
