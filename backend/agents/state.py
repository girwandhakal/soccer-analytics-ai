"""LangGraph state definition for the Phase 2 conversational SQL analyst."""

from typing import Any, TypedDict


class AnalystState(TypedDict, total=False):
    conversation_id: str
    turn_id: str
    turn_index: int
    user_message: str
    history: list[dict[str, str]]
    resolved_entities: dict[str, list[dict[str, Any]]]
    effective_filters: dict[str, Any]
    intent: str
    spatial_tools: list[str]
    match_stage_hint: str | None
    clarification_message: str | None
    generated_sql: str | None
    query_columns: list[str]
    query_rows: list[dict[str, Any]]
    query_truncated: bool
    sql_error: str | None
    repair_attempts: int
    status: str
    answer_markdown: str
    reasoning_steps: list[dict[str, Any]]
    datasets: list[dict[str, Any]]
    charts: list[dict[str, Any]]
    tool_datasets: list[dict[str, Any]]
    tool_charts: list[dict[str, Any]]
    client_turn_id: str | None
    model_name: str
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    reasoning_tokens: int
    estimated_cost_usd: float
    last_step_usage: dict[str, Any]
