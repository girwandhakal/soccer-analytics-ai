"""LangGraph state definition for the Phase 2 conversational SQL analyst."""

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field

from backend.api.schemas import SequenceOutcome, SequenceSortBy


class TurnPlan(BaseModel):
    intent: Literal["quantitative_sql", "spatial_analysis", "comparison", "tactical_search", "clarification", "unanswerable"] = Field(
        description=(
            "Use tactical_search to retrieve specific possessions or find comparable plays. "
            "Use spatial_analysis for shot maps, passing networks, xG race timelines, or pitch heatmaps; "
            "quantitative_sql for general 2022 World Cup rankings, comparisons, or SQL questions; "
            "unanswerable if out of scope."
        )
    )
    tactical_query: str | None = Field(
        default=None, description="Tactical pattern terms, excluding structured filters and reference-shot details.",
    )
    reference_shot_hint: str | None = Field(
        default=None, description="Ordinal goal reference such as '2nd goal'. Also resolve its team and match stage.",
    )
    sequence_outcome_filter: SequenceOutcome = "any"
    play_pattern_filter: str | None = Field(
        default=None, description="Exact StatsBomb play pattern when explicitly requested, e.g. 'From Counter'.",
    )
    tactical_top_k: int | None = Field(
        default=None, ge=1, le=20,
        description=(
            "Number of sequences to return for tactical_search. Use 1 for singular or superlative requests "
            "like 'the quickest', 'the fastest', 'the highest xG', 'the best', or a single play; "
            "use the requested count when specified (e.g. 'top 3'); otherwise leave null for 5."
        ),
    )
    tactical_sort_by: SequenceSortBy = Field(
        default="relevance",
        description=(
            "Sort order for tactical_search: 'duration_asc' for quickest/fastest/shortest, "
            "'duration_desc' for longest duration, 'xg_desc' for highest xG, "
            "'passes_desc' for most passes, 'passes_asc' for fewest passes, or 'relevance'."
        ),
    )
    spatial_tools: list[Literal["shot_map", "pass_network", "xg_race", "pitch_heatmap"]] = Field(
        default_factory=list,
        description="Spatial/tactical tools to run when intent='spatial_analysis'.",
    )
    match_stage_hint: str | None = Field(
        default=None,
        description="Optional stage name like 'Final', 'Semi-finals', 'Quarter-finals', or 'Round of 16' when a specific match is named.",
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


def tactical_context(plan: TurnPlan, message: str, prior: dict[str, Any] | None) -> dict[str, Any]:
    context = {} if plan.reset_prior_entities else dict(prior or {})
    if plan.tactical_query or plan.reference_shot_hint:
        context = {
            "query": plan.tactical_query,
            "reference_shot_hint": plan.reference_shot_hint,
            "reference_stage": plan.match_stage_hint if plan.reference_shot_hint else None,
        }
    elif not context and plan.tactical_sort_by == "relevance":
        context["query"] = message[:2048]
    if plan.sequence_outcome_filter != "any" or "outcome" not in context:
        context["outcome"] = plan.sequence_outcome_filter
    if plan.play_pattern_filter:
        context["play_pattern"] = plan.play_pattern_filter
    if plan.tactical_top_k is not None or "top_k" not in context:
        context["top_k"] = plan.tactical_top_k if plan.tactical_top_k is not None else 5
    if plan.tactical_sort_by != "relevance" or "sort_by" not in context:
        context["sort_by"] = plan.tactical_sort_by
    if plan.match_stage_hint and not plan.reference_shot_hint:
        context["stage_name"] = plan.match_stage_hint
    elif plan.stage_filter != "keep":
        context.pop("stage_name", None)
    return context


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
    sequence_scope_note: str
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
