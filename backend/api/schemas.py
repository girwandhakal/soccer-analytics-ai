"""Pydantic request, response, SSE, dataset, and chart schemas for FastAPI."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator


ChartType = Literal[
    "table",
    "bar_chart",
    "pie_chart",
    "radar_chart",
    "scatter_plot",
    "timeline",
    "line_chart",
    "quadrant_scatter",
    "pizza_chart",
    "heatmap_matrix",
    "shot_map",
    "sequence_map",
    "dual_shot_map",
    "pass_network",
    "pitch_heatmap",
    "pass_sonar",
    "xg_timeline",
    "kpi_card",
]
ColumnType = Literal["string", "number", "integer", "boolean", "date"]
TurnStatus = Literal["answered", "partial", "clarification", "unanswerable", "error"]


SequenceSearchMode = Literal["hybrid_vector", "spatial_similarity", "fts_fallback"]
SequenceOutcome = Literal["any", "shot", "goal"]
SequenceSortBy = Literal["relevance", "duration_asc", "duration_desc", "xg_desc", "passes_desc", "passes_asc"]


class DatasetColumn(BaseModel):
    key: str
    label: str
    type: ColumnType
    unit: str | None = None


class DatasetProvenance(BaseModel):
    competition_id: int = 43
    season_id: int = 106
    metric_catalog_version: str = "v1.0.0"
    generated_sql: str | None = None
    dataset_revision: str | None = None
    truncated: bool = False
    coordinate_system: str | None = None
    scope_note: str | None = None


class ReferenceLine(BaseModel):
    axis: Literal["x", "y"]
    value: float | str
    label: str | None = None


class DatasetSpec(BaseModel):
    id: str
    title: str
    columns: list[DatasetColumn]
    rows: list[dict[str, Any]]
    provenance: DatasetProvenance = Field(default_factory=DatasetProvenance)


class ChartSpec(BaseModel):
    id: str
    type: ChartType
    title: str
    subtitle: str | None = None
    data_source: str
    secondary_data_source: str | None = None
    x_key: str | None = None
    y_key: str | None = None
    series_keys: list[str] = Field(default_factory=list)
    category_key: str | None = None
    value_keys: list[str] = Field(default_factory=list)
    label_key: str | None = None
    orientation: Literal["vertical", "horizontal"] | None = None
    variant: Literal["default", "lollipop", "stacked", "grouped"] | None = None
    size_key: str | None = None
    color_key: str | None = None
    x2_key: str | None = None
    y2_key: str | None = None
    weight_key: str | None = None
    node_id_key: str | None = None
    source_key: str | None = None
    target_key: str | None = None
    highlight_values: list[str] = Field(default_factory=list)
    reference_lines: list[ReferenceLine] = Field(default_factory=list)
    pitch_mode: Literal["full", "attacking_half"] | None = None
    layout: Literal["full", "half"] = "full"
    benchmark_values: list[float] = Field(default_factory=list)
    cohort_label: str | None = None
    cohort_size: int | None = None
    comparison_labels: list[str] = Field(default_factory=list)


class SequenceFilters(BaseModel):
    competition_id: int = Field(default=43, gt=0)
    season_id: int = Field(default=106, gt=0)
    match_id: int | None = Field(default=None, gt=0)
    team_id: int | None = Field(default=None, gt=0)
    stage_name: str | None = Field(default=None, max_length=100)
    play_pattern: str | None = Field(default=None, max_length=100)
    involved_player_ids: list[int] = Field(default_factory=list, max_length=20)
    ended_in_shot: bool | None = None
    ended_in_goal: bool | None = None


class SequenceSearchRequest(BaseModel):
    query: str | None = Field(default=None, min_length=1, max_length=2048)
    reference_possession_uid: str | None = Field(default=None, pattern=r"^[0-9]+_[0-9]+$")
    filters: SequenceFilters = Field(default_factory=SequenceFilters)
    top_k: int = Field(default=5, ge=1, le=20)
    sort_by: SequenceSortBy = "relevance"

    @model_validator(mode="after")
    def _require_query_or_reference(self) -> "SequenceSearchRequest":
        if self.query is not None:
            self.query = self.query.strip()
            if not self.query:
                raise ValueError("Tactical query must not be blank.")
        if self.query is None and self.reference_possession_uid is None and self.sort_by == "relevance":
            raise ValueError("Provide a tactical query or a reference possession.")
        return self


class SequenceSearchResponse(BaseModel):
    datasets: list[DatasetSpec] = Field(min_length=2, max_length=2)
    charts: list[ChartSpec] = Field(min_length=1, max_length=1)
    search_mode: SequenceSearchMode
    scope_note: str
    model_version: str
    cache_hit: bool = False


class XPassScorerStatus(BaseModel):
    ready: bool = False
    circuit_breaker: Literal["closed", "open", "half_open"] = "closed"
    model_version: str | None = None
    model_alias: str | None = None
    mlflow_run_id: str | None = None
    available_aliases: list[str] = Field(default_factory=list)


class XPassPredictRequest(BaseModel):
    start_x: float = Field(ge=0.0, le=120.0)
    start_y: float = Field(ge=0.0, le=80.0)
    end_x: float = Field(ge=0.0, le=120.0)
    end_y: float = Field(ge=0.0, le=80.0)
    under_pressure: bool = False
    height_name: Literal["Ground Pass", "Low Pass", "High Pass"] = "Ground Pass"
    is_cross: bool = False
    model_alias: str = Field(default="champion", pattern=r"^[a-z0-9_-]{1,32}$")

    @model_validator(mode="after")
    def _non_zero_length(self) -> "XPassPredictRequest":
        if abs(self.end_x - self.start_x) <= 1e-6 and abs(self.end_y - self.start_y) <= 1e-6:
            raise ValueError("Pass start and end coordinates must be distinct.")
        return self


class XPassContribution(BaseModel):
    feature: str
    label: str
    value: float
    delta: float


class XPassPredictResponse(BaseModel):
    probability: float
    difficulty_band: Literal["Easy", "Medium", "Hard", "Very Hard"]
    derived_features: dict[str, float]
    contributions: list[XPassContribution]
    model_name: str
    model_version: str
    model_alias: str
    mlflow_run_id: str
    feature_schema_version: str
    dataset_revision: str
    elapsed_ms: float
    dataset_key: str | None = None
    display_label: str | None = None
    train_match_count: int | None = None
    train_pass_count: int | None = None


class XPassModelInfo(BaseModel):
    model_alias: str
    model_name: str
    model_version: str
    mlflow_run_id: str
    feature_schema_version: str
    dataset_revision: str
    dataset_key: str
    display_label: str
    train_match_count: int
    train_pass_count: int
    refit_all_matches: bool
    model_family: str | None = None
    feature_count: int | None = None
    cv_metrics: dict[str, float] = Field(default_factory=dict)


class XPassModelsResponse(BaseModel):
    default_alias: str
    models: list[XPassModelInfo]


class SystemStatus(BaseModel):
    pgvector: bool
    valkey: bool
    bentoml: bool
    indexed_sequence_count: int
    circuit_breaker: Literal["closed", "open", "half_open"]
    model_version: str
    xpass_scorer: XPassScorerStatus | None = None


class ComparisonRequest(BaseModel):
    mode: Literal["player", "team"]
    entity_a_id: int = Field(gt=0)
    entity_b_id: int = Field(gt=0)
    stage_scope: Literal["all", "group", "knockout"] = "all"
    role_bucket: str | None = None
    min_minutes: int = Field(default=180, ge=0, le=10000)


class ComparisonDeltaMetric(BaseModel):
    key: str
    label: str
    unit: str
    value_a: float | None
    value_b: float | None
    delta: float | None
    pct_diff: float | None
    cohort_avg: float | None


class CohortBenchmark(BaseModel):
    cohort_label: str
    cohort_size: int
    means: dict[str, float | None]
    medians: dict[str, float | None]


class ComparisonEntity(BaseModel):
    entity_id: int
    entity_name: str
    nickname: str | None = None
    team_name: str
    role_bucket: str | None
    matches_played: int
    minutes_played: float
    eligible: bool
    totals: dict[str, float]
    per90: dict[str, float | None]
    percentiles: dict[str, float | None]


class ComparisonResponse(BaseModel):
    entity_a: ComparisonEntity
    entity_b: ComparisonEntity
    cohort_label: str
    cohort_size: int
    benchmark: CohortBenchmark
    deltas: list[ComparisonDeltaMetric]
    shots_a: DatasetSpec
    shots_b: DatasetSpec
    cohort_scatter: DatasetSpec
    datasets: list[DatasetSpec]
    charts: list[ChartSpec]


class VisualPlan(BaseModel):
    charts: list[ChartSpec] = Field(default_factory=list, max_length=3)


class ReasoningStep(BaseModel):
    step: str
    label: str
    detail: str
    elapsed_ms: int | None = None


class TurnUsage(BaseModel):
    model_name: str | None = None
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    estimated_cost_usd: float = 0.0


class CreateConversationRequest(BaseModel):
    competition_id: int = 43
    season_id: int = 106


class CreateConversationResponse(BaseModel):
    conversation_id: str
    competition_id: int
    season_id: int
    created_at: str


class ChatRecommendation(BaseModel):
    kind: Literal["visualization", "query"]
    prompt: str


class TurnRequest(BaseModel):
    client_turn_id: UUID
    message: str = Field(..., min_length=1, max_length=4000)
    context: dict[str, Any] = Field(default_factory=dict)

    @field_validator("message")
    @classmethod
    def _strip_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("message must not be blank.")
        return stripped


class TurnResponsePayload(BaseModel):
    turn_id: str
    client_turn_id: str | None = None
    conversation_id: str
    turn_index: int
    user_message: str
    status: TurnStatus
    answer_markdown: str
    resolved_entities: dict[str, Any] = Field(default_factory=dict)
    effective_filters: dict[str, Any] = Field(default_factory=dict)
    generated_sql: str | None = None
    reasoning_steps: list[ReasoningStep] = Field(default_factory=list)
    datasets: list[DatasetSpec] = Field(default_factory=list)
    charts: list[ChartSpec] = Field(default_factory=list)
    usage: TurnUsage = Field(default_factory=TurnUsage)
    replayed: bool = False
    created_at: str | None = None


class ConversationSummaryResponse(BaseModel):
    conversation_id: str
    title: str
    competition_id: int
    season_id: int
    turn_count: int
    created_at: str
    updated_at: str


class ConversationDetailResponse(BaseModel):
    conversation_id: str
    competition_id: int
    season_id: int
    created_at: str
    updated_at: str
    turns: list[TurnResponsePayload] = Field(default_factory=list)


class PaginatedResponse(BaseModel):
    items: list[dict[str, Any]]
    total: int
    limit: int
    offset: int


class CreateDashboardRequest(BaseModel):
    title: str = Field(default="Untitled Dashboard", min_length=1, max_length=120)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("title must not be blank.")
        return stripped


class UpdateDashboardRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("title must not be blank.")
        return stripped


class AddDashboardWidgetRequest(BaseModel):
    chart: ChartSpec
    dataset: DatasetSpec
    secondary_dataset: DatasetSpec | None = None
    col_span: Literal[1, 2] = 1


class UpdateDashboardWidgetRequest(BaseModel):
    position: int | None = Field(default=None, ge=0)
    col_span: Literal[1, 2] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=120)
    subtitle: str | None = Field(default=None, max_length=120)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("title must not be blank.")
        return stripped

    @field_validator("subtitle")
    @classmethod
    def _strip_subtitle(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()


class DashboardWidgetLayoutItem(BaseModel):
    widget_id: UUID
    x: int = Field(..., ge=0, le=11)
    y: int = Field(..., ge=0)
    w: int = Field(..., ge=1, le=12)
    h: int = Field(..., ge=1, le=24)


class UpdateDashboardLayoutRequest(BaseModel):
    items: list[DashboardWidgetLayoutItem] = Field(default_factory=list)


class DashboardWidgetResponse(BaseModel):
    widget_id: str
    dashboard_id: str
    position: int
    col_span: Literal[1, 2]
    x: int = 0
    y: int = 0
    w: int = 6
    h: int = 8
    chart: ChartSpec
    dataset: DatasetSpec
    secondary_dataset: DatasetSpec | None = None
    created_at: str


class DashboardSummaryResponse(BaseModel):
    dashboard_id: str
    title: str
    is_current: bool
    widget_count: int = 0
    created_at: str
    updated_at: str


class DashboardDetailResponse(BaseModel):
    dashboard_id: str
    title: str
    is_current: bool
    created_at: str
    updated_at: str
    widgets: list[DashboardWidgetResponse] = Field(default_factory=list)
