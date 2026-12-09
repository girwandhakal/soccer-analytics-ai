"""FastAPI application exposing Phase 3 REST explorers and SSE analyst chat."""

from contextlib import asynccontextmanager
import json
import os
import time
from typing import Any, Iterator, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import psycopg
from psycopg.rows import dict_row

from backend.agents.graph import build_analyst_graph
from backend.api import explorers
from backend.api.schemas import (
    ChartSpec,
    ConversationDetailResponse,
    CreateConversationRequest,
    CreateConversationResponse,
    DatasetSpec,
    PaginatedResponse,
    ReasoningStep,
    TurnRequest,
    TurnResponsePayload,
    TurnUsage,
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


def _node_progress_payload(
    node_name: str,
    update: dict[str, Any] | None,
    elapsed_ms: int,
) -> dict[str, Any]:
    update = update or {}
    steps = update.get("reasoning_steps") or []
    latest_step = steps[-1] if steps else None

    labels = {
        "load_session": "Loading conversation context",
        "plan_and_resolve": "Resolving entities and filters",
        "generate_sql": "Repairing SQL" if update.get("sql_error") else "Drafting analytical SQL",
        "execute_sql": "Executing read-only query",
        "synthesize_answer": "Composing answer and visuals",
        "handle_failure": "Handling query failure",
        "save_turn": "Persisting response",
    }
    detail = latest_step.get("detail") if isinstance(latest_step, dict) else ""
    if not detail and node_name == "generate_sql" and update.get("generated_sql"):
        detail = "SQL candidate generated"
    if not detail and node_name == "load_session":
        detail = f"Turn #{update.get('turn_index', 1)}"

    return {
        "node": node_name,
        "label": labels.get(node_name, node_name),
        "detail": detail,
        "elapsed_ms": elapsed_ms,
        "generated_sql": update.get("generated_sql"),
        "status": update.get("status"),
    }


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

    @app.get("/api/v1/editions")
    def get_editions() -> dict[str, Any]:
        items = explorers.list_editions(dsn=app.state.dsn)
        return {"items": items, "total": len(items)}

    @app.get("/api/v1/players", response_model=PaginatedResponse)
    def get_players(
        competition_id: int = Query(43, ge=1),
        season_id: int = Query(106, ge=1),
        team_id: int | None = Query(None, ge=1),
        role_bucket: Literal["GK", "DF", "MF", "FW"] | None = Query(None),
        min_minutes: float = Query(0.0, ge=0.0),
        q: str | None = Query(None, max_length=120),
        sort: str = Query("goals"),
        order: Literal["asc", "desc"] = Query("desc"),
        limit: int = Query(25, ge=1, le=100),
        offset: int = Query(0, ge=0),
    ) -> PaginatedResponse:
        if sort not in explorers.PLAYER_SORT_COLUMNS:
            raise HTTPException(status_code=422, detail=f"Invalid sort field: {sort}")
        data = explorers.list_players(
            competition_id=competition_id,
            season_id=season_id,
            team_id=team_id,
            role_bucket=role_bucket,
            min_minutes=min_minutes,
            q=q,
            sort=sort,
            order=order,
            limit=limit,
            offset=offset,
            dsn=app.state.dsn,
        )
        return PaginatedResponse(**data)

    @app.get("/api/v1/players/{player_id}")
    def get_player(
        player_id: int,
        competition_id: int = Query(43, ge=1),
        season_id: int = Query(106, ge=1),
    ) -> dict[str, Any]:
        detail = explorers.get_player_detail(
            player_id,
            competition_id=competition_id,
            season_id=season_id,
            dsn=app.state.dsn,
        )
        if detail is None:
            raise HTTPException(status_code=404, detail="Player not found")
        return detail

    @app.get("/api/v1/teams", response_model=PaginatedResponse)
    def get_teams(
        competition_id: int = Query(43, ge=1),
        season_id: int = Query(106, ge=1),
        q: str | None = Query(None, max_length=120),
        sort: str = Query("goals_for"),
        order: Literal["asc", "desc"] = Query("desc"),
        limit: int = Query(32, ge=1, le=100),
        offset: int = Query(0, ge=0),
    ) -> PaginatedResponse:
        if sort not in explorers.TEAM_SORT_COLUMNS:
            raise HTTPException(status_code=422, detail=f"Invalid sort field: {sort}")
        data = explorers.list_teams(
            competition_id=competition_id,
            season_id=season_id,
            q=q,
            sort=sort,
            order=order,
            limit=limit,
            offset=offset,
            dsn=app.state.dsn,
        )
        return PaginatedResponse(**data)

    @app.get("/api/v1/teams/{team_id}")
    def get_team(
        team_id: int,
        competition_id: int = Query(43, ge=1),
        season_id: int = Query(106, ge=1),
    ) -> dict[str, Any]:
        detail = explorers.get_team_detail(
            team_id,
            competition_id=competition_id,
            season_id=season_id,
            dsn=app.state.dsn,
        )
        if detail is None:
            raise HTTPException(status_code=404, detail="Team not found")
        return detail

    @app.get("/api/v1/matches", response_model=PaginatedResponse)
    def get_matches(
        competition_id: int = Query(43, ge=1),
        season_id: int = Query(106, ge=1),
        stage_name: str | None = Query(None, max_length=80),
        team_id: int | None = Query(None, ge=1),
        limit: int = Query(64, ge=1, le=100),
        offset: int = Query(0, ge=0),
    ) -> PaginatedResponse:
        data = explorers.list_matches(
            competition_id=competition_id,
            season_id=season_id,
            stage_name=stage_name,
            team_id=team_id,
            limit=limit,
            offset=offset,
            dsn=app.state.dsn,
        )
        return PaginatedResponse(**data)

    @app.get("/api/v1/matches/{match_id}")
    def get_match(match_id: int) -> dict[str, Any]:
        detail = explorers.get_match_detail(match_id, dsn=app.state.dsn)
        if detail is None:
            raise HTTPException(status_code=404, detail="Match not found")
        return detail

    @app.get("/api/v1/matches/{match_id}/events", response_model=PaginatedResponse)
    def get_match_events(
        match_id: int,
        period: int | None = Query(None, ge=1, le=5),
        team_id: int | None = Query(None, ge=1),
        type_name: str | None = Query(None, max_length=80),
        limit: int = Query(100, ge=1, le=200),
        offset: int = Query(0, ge=0),
    ) -> PaginatedResponse:
        data = explorers.list_match_events(
            match_id,
            period=period,
            team_id=team_id,
            type_name=type_name,
            limit=limit,
            offset=offset,
            dsn=app.state.dsn,
        )
        if data is None:
            raise HTTPException(status_code=404, detail="Match not found")
        return PaginatedResponse(**data)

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

                for chunk in graph_app.stream(initial_state, stream_mode="updates"):
                    now = time.perf_counter()
                    elapsed_ms = int((now - prev_ts) * 1000)
                    prev_ts = now
                    for node_name, update in chunk.items():
                        if isinstance(update, dict):
                            accumulated.update(update)
                        yield _sse_event(
                            "progress",
                            _node_progress_payload(
                                node_name,
                                update if isinstance(update, dict) else None,
                                elapsed_ms,
                            ),
                        )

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
