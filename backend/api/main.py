"""FastAPI application exposing health, editions, dashboards, and SSE analyst chat."""

from asyncio import sleep
from contextlib import asynccontextmanager
import json
import os
import time
from typing import Any, AsyncIterator, Iterator
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import psycopg
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg.rows import dict_row

from backend.agents.graph import build_analyst_graph
from backend.api import comparisons, dashboards, explorers, recommendations, xpass
from backend.api.schemas import (
    AddDashboardWidgetRequest,
    ChartSpec,
    ComparisonRequest,
    ComparisonResponse,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    CreateConversationRequest,
    CreateConversationResponse,
    CreateDashboardRequest,
    DashboardDetailResponse,
    DashboardSummaryResponse,
    DashboardWidgetResponse,
    DatasetSpec,
    ReasoningStep,
    SequenceFilters,
    SequenceSearchRequest,
    SequenceSearchResponse,
    SystemStatus,
    TurnRequest,
    TurnResponsePayload,
    TurnUsage,
    UpdateDashboardLayoutRequest,
    UpdateDashboardRequest,
    UpdateDashboardWidgetRequest,
)
from backend.services.inference_gateway import get_inference_gateway
from backend.services.xpass_gateway import get_xpass_gateway
from backend.tools.search_sequences import (
    SequenceNotFound,
    find_similar_sequences,
    search_tactical_sequences,
    tactical_db_status,
)
from data.ingestion.db import resolve_dsn, resolve_env


DEFAULT_INFLIGHT_TIMEOUT_S = 120


def _sse_event(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"


def _row_to_turn_payload(row: dict[str, Any], *, replayed: bool = False) -> TurnResponsePayload:
    datasets = [DatasetSpec.model_validate(ds) for ds in (row.get("datasets") or [])]
    charts = [ChartSpec.model_validate(ch) for ch in (row.get("charts") or [])]
    reasoning_steps = [
        ReasoningStep.model_validate(step) for step in (row.get("reasoning_steps") or [])
    ]
    created_at = row.get("created_at")
    return TurnResponsePayload(
        turn_id=str(row["turn_id"]),
        client_turn_id=str(row["client_turn_id"]) if row.get("client_turn_id") else None,
        conversation_id=str(row["conversation_id"]),
        turn_index=int(row["turn_index"]),
        user_message=str(row["user_message"]),
        status=row["status"],
        answer_markdown=str(row.get("answer_markdown") or ""),
        resolved_entities=dict(row.get("resolved_entities") or {}),
        effective_filters=dict(row.get("effective_filters") or {}),
        generated_sql=row.get("generated_sql"),
        reasoning_steps=reasoning_steps,
        datasets=datasets,
        charts=charts,
        usage=TurnUsage(
            model_name=row.get("model_name"),
            input_tokens=int(row.get("input_tokens") or 0),
            cached_tokens=int(row.get("cached_tokens") or 0),
            output_tokens=int(row.get("output_tokens") or 0),
            reasoning_tokens=int(row.get("reasoning_tokens") or 0),
            estimated_cost_usd=float(row.get("estimated_cost_usd") or 0.0),
        ),
        replayed=replayed,
        created_at=created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
    )


def _reserve_turn(
    dsn: str | None,
    conv_str: str,
    client_turn_str: str,
    message: str,
    timeout_s: int,
) -> tuple[str, int, TurnResponsePayload | None]:
    """Claim an in-flight turn slot under row lock, or return a completed replay."""
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        conv = conn.execute(
            "SELECT conversation_id FROM ai.conversations WHERE conversation_id = %s FOR UPDATE;",
            (conv_str,),
        ).fetchone()
        if conv is None:
            raise HTTPException(status_code=404, detail="Conversation not found")

        # Expire stale in-flight locks so abandoned streams cannot permanently block a chat.
        conn.execute(
            """
            UPDATE ai.conversation_turns
            SET turn_state = 'error',
                status = 'error',
                error_message = COALESCE(error_message, 'Turn timed out'),
                updated_at = now()
            WHERE conversation_id = %s
              AND turn_state = 'in_flight'
              AND updated_at < now() - make_interval(secs => %s);
            """,
            (conv_str, timeout_s),
        )

        existing = conn.execute(
            """
            SELECT * FROM ai.conversation_turns
            WHERE conversation_id = %s AND client_turn_id = %s;
            """,
            (conv_str, client_turn_str),
        ).fetchone()

        if existing is not None:
            if existing["user_message"] != message:
                raise HTTPException(
                    status_code=409,
                    detail="client_turn_id already used with a different message.",
                )
            if existing["turn_state"] == "in_flight":
                raise HTTPException(status_code=409, detail="This turn is already in progress.")
            if existing["turn_state"] == "completed":
                return (
                    str(existing["turn_id"]),
                    int(existing["turn_index"]),
                    _row_to_turn_payload(dict(existing), replayed=True),
                )

            other_inflight = conn.execute(
                """
                SELECT 1 FROM ai.conversation_turns
                WHERE conversation_id = %s AND turn_state = 'in_flight' AND turn_id <> %s;
                """,
                (conv_str, str(existing["turn_id"])),
            ).fetchone()
            if other_inflight is not None:
                raise HTTPException(status_code=409, detail="Another turn is currently in progress.")

            turn_id = str(existing["turn_id"])
            turn_index = int(existing["turn_index"])
            conn.execute(
                """
                UPDATE ai.conversation_turns
                SET turn_state = 'in_flight',
                    status = 'in_flight',
                    error_message = NULL,
                    updated_at = now()
                WHERE turn_id = %s;
                """,
                (turn_id,),
            )
            conn.commit()
            return turn_id, turn_index, None

        active = conn.execute(
            "SELECT 1 FROM ai.conversation_turns WHERE conversation_id = %s AND turn_state = 'in_flight';",
            (conv_str,),
        ).fetchone()
        if active is not None:
            raise HTTPException(status_code=409, detail="Another turn is currently in progress.")

        max_row = conn.execute(
            "SELECT COALESCE(MAX(turn_index), 0) AS max_idx FROM ai.conversation_turns WHERE conversation_id = %s;",
            (conv_str,),
        ).fetchone()
        turn_index = int(max_row["max_idx"]) + 1
        turn_id = str(uuid4())
        conn.execute(
            """
            INSERT INTO ai.conversation_turns (
                turn_id, conversation_id, client_turn_id, turn_index,
                user_message, status, turn_state, answer_markdown
            ) VALUES (%s, %s, %s, %s, %s, 'in_flight', 'in_flight', '');
            """,
            (turn_id, conv_str, client_turn_str, turn_index, message),
        )
        conn.commit()
        return turn_id, turn_index, None


def _mark_turn_error(dsn: str | None, turn_id: str, error_message: str) -> None:
    with psycopg.connect(resolve_dsn(dsn)) as err_conn:
        err_conn.execute(
            """
            UPDATE ai.conversation_turns
            SET turn_state = 'error',
                status = 'error',
                error_message = %s,
                updated_at = now()
            WHERE turn_id = %s;
            """,
            (error_message, turn_id),
        )
        err_conn.commit()


def create_app(graph: Any | None = None, dsn: str | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> Iterator[None]:
        yield

    app = FastAPI(
        title="2022 FIFA World Cup Analytics API",
        version="0.3.0",
        lifespan=lifespan,
    )
    app.state.graph = graph
    app.state.dsn = dsn
    app.include_router(xpass.router)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _get_graph() -> Any:
        if app.state.graph is None:
            app.state.graph = build_analyst_graph(dsn=app.state.dsn)
        return app.state.graph

    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        try:
            db_info = explorers.check_db_health(dsn=app.state.dsn)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Database unavailable: {exc}") from exc
        return {"status": "ok", **db_info}

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/api/v1/system/status")
    def system_status() -> SystemStatus:
        try:
            database = tactical_db_status(dsn=app.state.dsn)
        except (psycopg.Error, ValueError):
            database = {"pgvector": False, "indexed_sequence_count": 0}
        return SystemStatus(
            **database,
            **get_inference_gateway().readiness(),
            xpass_scorer=get_xpass_gateway().readiness(),
        )

    @app.post("/api/v1/sequences/search")
    def post_sequences_search(body: SequenceSearchRequest) -> SequenceSearchResponse:
        try:
            return search_tactical_sequences(
                body.query, body.filters, body.reference_possession_uid, body.top_k,
                sort_by=body.sort_by, dsn=app.state.dsn,
            )
        except SequenceNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (psycopg.Error, ValueError) as exc:
            raise HTTPException(status_code=503, detail="The tactical sequence index is unavailable.") from exc

    @app.get("/api/v1/sequences/{possession_uid}/similar")
    def get_similar_sequences(
        possession_uid: str,
        top_k: int = Query(default=5, ge=1, le=20),
        competition_id: int = Query(default=43, gt=0),
        season_id: int = Query(default=106, gt=0),
        match_id: int | None = Query(default=None, gt=0),
        team_id: int | None = Query(default=None, gt=0),
        stage_name: str | None = Query(default=None, max_length=100),
        play_pattern: str | None = Query(default=None, max_length=100),
        involved_player_ids: list[int] | None = Query(default=None, max_length=20),
        ended_in_goal: bool | None = None,
        ended_in_shot: bool | None = None,
    ) -> SequenceSearchResponse:
        filters = SequenceFilters(
            competition_id=competition_id, season_id=season_id, match_id=match_id, team_id=team_id,
            stage_name=stage_name, play_pattern=play_pattern, involved_player_ids=involved_player_ids or [],
            ended_in_goal=ended_in_goal, ended_in_shot=ended_in_shot,
        )
        try:
            return find_similar_sequences(possession_uid, filters, top_k, dsn=app.state.dsn)
        except SequenceNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (psycopg.Error, ValueError) as exc:
            raise HTTPException(status_code=503, detail="The tactical sequence index is unavailable.") from exc

    @app.get("/api/v1/editions")
    def get_editions() -> dict[str, Any]:
        items = explorers.list_editions(dsn=app.state.dsn)
        return {"items": items, "total": len(items)}

    @app.get("/api/v1/compare/entities")
    def get_comparison_entities(search: str = "") -> dict[str, Any]:
        return comparisons.list_entities(search, dsn=app.state.dsn)

    @app.post("/api/v1/compare", response_model=ComparisonResponse)
    def post_comparison(body: ComparisonRequest) -> ComparisonResponse:
        try:
            return comparisons.run_comparison(body, dsn=app.state.dsn)
        except comparisons.ComparisonNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/v1/dashboards", response_model=list[DashboardSummaryResponse])
    def get_dashboards() -> list[DashboardSummaryResponse]:
        return dashboards.list_dashboards(dsn=app.state.dsn)

    @app.post("/api/v1/dashboards", status_code=201, response_model=DashboardDetailResponse)
    def post_dashboard(body: CreateDashboardRequest | None = None) -> DashboardDetailResponse:
        req = body or CreateDashboardRequest()
        return dashboards.create_dashboard(req.title, dsn=app.state.dsn)

    @app.get("/api/v1/dashboards/current", response_model=DashboardDetailResponse)
    def get_current_dashboard() -> DashboardDetailResponse:
        return dashboards.get_current_dashboard(dsn=app.state.dsn)

    @app.get("/api/v1/dashboards/{dashboard_id}", response_model=DashboardDetailResponse)
    def get_dashboard(dashboard_id: UUID) -> DashboardDetailResponse:
        detail = dashboards.get_dashboard(str(dashboard_id), dsn=app.state.dsn)
        if detail is None:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        return detail

    @app.patch("/api/v1/dashboards/{dashboard_id}", response_model=DashboardSummaryResponse)
    def patch_dashboard(dashboard_id: UUID, body: UpdateDashboardRequest) -> DashboardSummaryResponse:
        updated = dashboards.update_dashboard_title(str(dashboard_id), body.title, dsn=app.state.dsn)
        if updated is None:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        return updated

    @app.delete("/api/v1/dashboards/{dashboard_id}", status_code=204)
    def remove_dashboard(dashboard_id: UUID) -> Response:
        deleted = dashboards.delete_dashboard(str(dashboard_id), dsn=app.state.dsn)
        if not deleted:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        return Response(status_code=204)

    @app.post("/api/v1/dashboards/{dashboard_id}/widgets", status_code=201, response_model=DashboardWidgetResponse)
    def post_dashboard_widget(dashboard_id: UUID, body: AddDashboardWidgetRequest) -> DashboardWidgetResponse:
        widget = dashboards.add_widget(str(dashboard_id), body, dsn=app.state.dsn)
        if widget is None:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        return widget

    @app.patch("/api/v1/dashboards/{dashboard_id}/widgets/{widget_id}", response_model=DashboardDetailResponse)
    def patch_dashboard_widget(
        dashboard_id: UUID,
        widget_id: UUID,
        body: UpdateDashboardWidgetRequest,
    ) -> DashboardDetailResponse:
        detail = dashboards.update_widget(str(dashboard_id), str(widget_id), body, dsn=app.state.dsn)
        if detail is None:
            raise HTTPException(status_code=404, detail="Dashboard or widget not found")
        return detail

    @app.delete("/api/v1/dashboards/{dashboard_id}/widgets/{widget_id}", response_model=DashboardDetailResponse)
    def remove_dashboard_widget(
        dashboard_id: UUID,
        widget_id: UUID,
    ) -> DashboardDetailResponse:
        detail = dashboards.delete_widget(str(dashboard_id), str(widget_id), dsn=app.state.dsn)
        if detail is None:
            raise HTTPException(status_code=404, detail="Dashboard or widget not found")
        return detail

    @app.put("/api/v1/dashboards/{dashboard_id}/layout", response_model=DashboardDetailResponse)
    def put_dashboard_layout(
        dashboard_id: UUID,
        body: UpdateDashboardLayoutRequest,
    ) -> DashboardDetailResponse:
        detail = dashboards.update_dashboard_layout(str(dashboard_id), body, dsn=app.state.dsn)
        if detail is None:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        return detail

    @app.get("/api/v1/chat/recommendations")
    def stream_chat_recommendations(conversation_id: UUID | None = None) -> StreamingResponse:
        context = {}
        if conversation_id is not None:
            context = recommendations.load_context(conversation_id, app.state.dsn)
            if context is None:
                raise HTTPException(status_code=404, detail="Conversation not found")

        async def stream() -> AsyncIterator[str]:
            for recommendation in recommendations.rotating_prompts(context):
                yield _sse_event("recommendation", recommendation.model_dump())
                await sleep(5)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/v1/conversations", response_model=list[ConversationSummaryResponse])
    def list_conversations() -> list[ConversationSummaryResponse]:
        with psycopg.connect(resolve_dsn(app.state.dsn), row_factory=dict_row) as conn:
            rows = conn.execute(
                """
                SELECT
                    c.conversation_id,
                    c.competition_id,
                    c.season_id,
                    c.created_at,
                    c.updated_at,
                    COUNT(t.turn_id) FILTER (WHERE t.turn_state = 'completed') AS turn_count,
                    (
                        SELECT t2.user_message
                        FROM ai.conversation_turns t2
                        WHERE t2.conversation_id = c.conversation_id
                          AND t2.turn_state = 'completed'
                        ORDER BY t2.turn_index ASC
                        LIMIT 1
                    ) AS first_message
                FROM ai.conversations c
                LEFT JOIN ai.conversation_turns t ON t.conversation_id = c.conversation_id
                GROUP BY c.conversation_id
                ORDER BY c.updated_at DESC, c.created_at DESC;
                """
            ).fetchall()

        summaries: list[ConversationSummaryResponse] = []
        for r in rows:
            first_msg = (r["first_message"] or "").strip()
            if first_msg:
                title = first_msg[:60].rstrip() + ("..." if len(first_msg) > 60 else "")
            else:
                title = "New Chat"
            summaries.append(
                ConversationSummaryResponse(
                    conversation_id=str(r["conversation_id"]),
                    title=title,
                    competition_id=int(r["competition_id"]),
                    season_id=int(r["season_id"]),
                    turn_count=int(r["turn_count"] or 0),
                    created_at=r["created_at"].isoformat(),
                    updated_at=r["updated_at"].isoformat(),
                )
            )
        return summaries

    @app.post("/api/v1/conversations", status_code=201, response_model=CreateConversationResponse)
    def create_conversation(body: CreateConversationRequest | None = None) -> CreateConversationResponse:
        req = body or CreateConversationRequest()
        conv_id = str(uuid4())
        with psycopg.connect(resolve_dsn(app.state.dsn), row_factory=dict_row) as conn:
            edition = conn.execute(
                """
                SELECT 1 FROM core.competition_editions
                WHERE competition_id = %s AND season_id = %s;
                """,
                (req.competition_id, req.season_id),
            ).fetchone()
            if edition is None:
                raise HTTPException(status_code=422, detail="Unknown competition edition")

            row = conn.execute(
                """
                INSERT INTO ai.conversations (conversation_id, competition_id, season_id)
                VALUES (%s, %s, %s)
                RETURNING conversation_id, competition_id, season_id, created_at;
                """,
                (conv_id, req.competition_id, req.season_id),
            ).fetchone()
            conn.commit()
        return CreateConversationResponse(
            conversation_id=str(row["conversation_id"]),
            competition_id=int(row["competition_id"]),
            season_id=int(row["season_id"]),
            created_at=row["created_at"].isoformat(),
        )

    @app.get("/api/v1/conversations/{conversation_id}", response_model=ConversationDetailResponse)
    def get_conversation(conversation_id: UUID) -> ConversationDetailResponse:
        conv_str = str(conversation_id)
        with psycopg.connect(resolve_dsn(app.state.dsn), row_factory=dict_row) as conn:
            conv = conn.execute(
                """
                SELECT conversation_id, competition_id, season_id, created_at, updated_at
                FROM ai.conversations
                WHERE conversation_id = %s;
                """,
                (conv_str,),
            ).fetchone()
            if conv is None:
                raise HTTPException(status_code=404, detail="Conversation not found")

            turn_rows = conn.execute(
                """
                SELECT *
                FROM ai.conversation_turns
                WHERE conversation_id = %s
                  AND turn_state = 'completed'
                ORDER BY turn_index ASC;
                """,
                (conv_str,),
            ).fetchall()

        return ConversationDetailResponse(
            conversation_id=str(conv["conversation_id"]),
            competition_id=int(conv["competition_id"]),
            season_id=int(conv["season_id"]),
            created_at=conv["created_at"].isoformat(),
            updated_at=conv["updated_at"].isoformat(),
            turns=[_row_to_turn_payload(dict(r)) for r in turn_rows],
        )

    @app.delete("/api/v1/conversations/{conversation_id}", status_code=204)
    def delete_conversation(conversation_id: UUID) -> Response:
        conv_str = str(conversation_id)
        with psycopg.connect(resolve_dsn(app.state.dsn), row_factory=dict_row) as conn:
            deleted = conn.execute(
                """
                DELETE FROM ai.conversations
                WHERE conversation_id = %s
                RETURNING conversation_id;
                """,
                (conv_str,),
            ).fetchone()
            if deleted is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            conn.commit()
        return Response(status_code=204)

    @app.post("/api/v1/conversations/{conversation_id}/turns")
    def post_conversation_turn(conversation_id: UUID, body: TurnRequest) -> StreamingResponse:
        conv_str = str(conversation_id)
        client_turn_str = str(body.client_turn_id)
        timeout_s = int(
            resolve_env("TURN_INFLIGHT_TIMEOUT_SECONDS")
            or os.environ.get("TURN_INFLIGHT_TIMEOUT_SECONDS")
            or DEFAULT_INFLIGHT_TIMEOUT_S
        )

        turn_id, turn_index, replay_payload = _reserve_turn(
            app.state.dsn,
            conv_str,
            client_turn_str,
            body.message,
            timeout_s,
        )

        def event_stream() -> Iterator[str]:
            yield _sse_event(
                "turn_started",
                {
                    "turn_id": turn_id,
                    "client_turn_id": client_turn_str,
                    "conversation_id": conv_str,
                    "turn_index": turn_index,
                },
            )

            if replay_payload is not None:
                for step in replay_payload.reasoning_steps:
                    yield _sse_event(
                        "progress",
                        {
                            "node": step.step,
                            "label": step.label,
                            "detail": step.detail,
                            "elapsed_ms": step.elapsed_ms or 0,
                        },
                    )
                yield _sse_event("response", replay_payload.model_dump())
                return

            try:
                graph_app = _get_graph()
                initial_state: dict[str, Any] = {
                    "conversation_id": conv_str,
                    "turn_id": turn_id,
                    "turn_index": turn_index,
                    "client_turn_id": client_turn_str,
                    "user_message": body.message,
                }
                accumulated: dict[str, Any] = dict(initial_state)
                prev_ts = time.perf_counter()

                for mode, chunk in graph_app.stream(
                    initial_state, stream_mode=["custom", "updates"]
                ):
                    now = time.perf_counter()
                    elapsed_ms = int((now - prev_ts) * 1000)
                    prev_ts = now
                    if mode == "custom" and isinstance(chunk, dict):
                        ev_type = chunk.get("type")
                        if ev_type in {"stage", "stage_done"}:
                            yield _sse_event(
                                "progress",
                                {
                                    "node": chunk.get("stage", ""),
                                    "stage": chunk.get("stage", ""),
                                    "phase": "start" if ev_type == "stage" else "done",
                                    "label": chunk.get("label", ""),
                                    "detail": chunk.get("detail", ""),
                                    "elapsed_ms": elapsed_ms,
                                    "generated_sql": chunk.get("generated_sql"),
                                },
                            )
                        elif ev_type in {"tool_start", "tool_result", "visuals", "answer_start", "text_delta"}:
                            yield _sse_event(ev_type, chunk)
                    elif mode == "updates" and isinstance(chunk, dict):
                        for update in chunk.values():
                            if isinstance(update, dict):
                                accumulated.update(update)

                payload = TurnResponsePayload(
                    turn_id=turn_id,
                    client_turn_id=client_turn_str,
                    conversation_id=conv_str,
                    turn_index=int(accumulated.get("turn_index", turn_index)),
                    user_message=body.message,
                    status=accumulated.get("status", "answered"),
                    answer_markdown=str(accumulated.get("answer_markdown") or ""),
                    resolved_entities=dict(accumulated.get("resolved_entities") or {}),
                    effective_filters=dict(accumulated.get("effective_filters") or {}),
                    generated_sql=accumulated.get("generated_sql"),
                    reasoning_steps=[
                        ReasoningStep.model_validate(s)
                        for s in (accumulated.get("reasoning_steps") or [])
                    ],
                    datasets=[
                        DatasetSpec.model_validate(ds)
                        for ds in (accumulated.get("datasets") or [])
                    ],
                    charts=[
                        ChartSpec.model_validate(ch)
                        for ch in (accumulated.get("charts") or [])
                    ],
                    usage=TurnUsage(
                        model_name=accumulated.get("model_name"),
                        input_tokens=int(accumulated.get("input_tokens") or 0),
                        cached_tokens=int(accumulated.get("cached_tokens") or 0),
                        output_tokens=int(accumulated.get("output_tokens") or 0),
                        reasoning_tokens=int(accumulated.get("reasoning_tokens") or 0),
                        estimated_cost_usd=float(accumulated.get("estimated_cost_usd") or 0.0),
                    ),
                    replayed=False,
                )
                yield _sse_event("response", payload.model_dump())
            except Exception as exc:
                _mark_turn_error(app.state.dsn, turn_id, str(exc))
                yield _sse_event(
                    "error",
                    {
                        "turn_id": turn_id,
                        "client_turn_id": client_turn_str,
                        "conversation_id": conv_str,
                        "message": str(exc),
                    },
                )

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return app


app = create_app()
