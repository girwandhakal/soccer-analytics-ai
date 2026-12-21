export type ChartType =
  | "table"
  | "bar_chart"
  | "pie_chart"
  | "radar_chart"
  | "scatter_plot"
  | "timeline"
  | "line_chart"
  | "quadrant_scatter"
  | "pizza_chart"
  | "heatmap_matrix"
  | "shot_map"
  | "sequence_map"
  | "dual_shot_map"
  | "pass_network"
  | "pitch_heatmap"
  | "pass_sonar"
  | "xg_timeline"
  | "kpi_card";

export type ReferenceLine = {
  axis: "x" | "y";
  value: number | string;
  label?: string | null;
};

export type JsonScalar = string | number | boolean | null;

export type DatasetColumn = {
  key: string;
  label: string;
  type: "string" | "number" | "integer" | "boolean" | "date";
  unit?: string | null;
};

export type DatasetSpec = {
  id: string;
  title: string;
  columns: DatasetColumn[];
  rows: Record<string, JsonScalar>[];
  provenance: {
    competition_id: number;
    season_id: number;
    metric_catalog_version: string;
    generated_sql?: string | null;
    dataset_revision?: string | null;
    truncated: boolean;
    coordinate_system?: string | null;
    scope_note?: string | null;
  };
};

export type ChartSpec = {
  id: string;
  type: ChartType;
  title: string;
  subtitle?: string | null;
  data_source: string;
  secondary_data_source?: string | null;
  x_key?: string | null;
  y_key?: string | null;
  series_keys?: string[];
  category_key?: string | null;
  value_keys?: string[];
  label_key?: string | null;
  orientation?: "vertical" | "horizontal" | null;
  variant?: "default" | "lollipop" | "stacked" | "grouped" | null;
  size_key?: string | null;
  color_key?: string | null;
  x2_key?: string | null;
  y2_key?: string | null;
  weight_key?: string | null;
  node_id_key?: string | null;
  source_key?: string | null;
  target_key?: string | null;
  highlight_values?: string[];
  reference_lines?: ReferenceLine[];
  pitch_mode?: "full" | "attacking_half" | null;
  layout?: "full" | "half";
  benchmark_values?: number[];
  cohort_label?: string | null;
  cohort_size?: number | null;
  comparison_labels?: string[];
};

export type SequenceFilters = {
  competition_id?: number;
  season_id?: number;
  match_id?: number;
  team_id?: number;
  stage_name?: string;
  play_pattern?: string;
  involved_player_ids?: number[];
  ended_in_shot?: boolean;
  ended_in_goal?: boolean;
};

export type SequenceSearchRequest = {
  query?: string;
  reference_possession_uid?: string;
  filters?: SequenceFilters;
  top_k?: number;
};

export type SequenceSearchResponse = {
  datasets: [DatasetSpec, DatasetSpec];
  charts: [ChartSpec];
  search_mode: "hybrid_vector" | "spatial_similarity" | "fts_fallback";
  scope_note: string;
  cache_hit: boolean;
  model_version: string;
};

export type SystemStatus = {
  pgvector: boolean;
  valkey: boolean;
  bentoml: boolean;
  indexed_sequence_count: number;
  circuit_breaker: "closed" | "open" | "half_open";
  model_version: string;
};

export function searchSequences(request: SequenceSearchRequest, signal?: AbortSignal) {
  return apiFetch<SequenceSearchResponse>("/api/v1/sequences/search", {
    method: "POST", body: JSON.stringify(request), signal,
  });
}

export function findSimilarSequences(
  possessionOrShotId: string,
  { filters, topK = 5, signal }: { filters?: SequenceFilters; topK?: number; signal?: AbortSignal } = {},
) {
  const params = new URLSearchParams({ top_k: String(topK) });
  for (const [key, value] of Object.entries(filters ?? {})) {
    if (Array.isArray(value)) {
      for (const id of value) params.append(key, String(id));
    } else if (value != null) {
      params.set(key, String(value));
    }
  }
  const path = "/api/v1/sequences/" + encodeURIComponent(possessionOrShotId) + "/similar?" + params;
  return apiFetch<SequenceSearchResponse>(path, { signal });
}

export function fetchSystemStatus(signal?: AbortSignal) {
  return apiFetch<SystemStatus>("/api/v1/system/status", { signal });
}

export type ComparisonMode = "player" | "team";
export type StageScope = "all" | "group" | "knockout";
export type ComparisonPlayer = {
  player_id: number; player_name: string; team_name: string;
  role_bucket: string | null; minutes_played: number;
};
export type ComparisonTeam = { team_id: number; team_name: string; matches_played: number };
export type ComparisonEntities = { players: ComparisonPlayer[]; teams: ComparisonTeam[] };
export type ComparisonRequest = {
  mode: ComparisonMode; entity_a_id: number; entity_b_id: number;
  stage_scope: StageScope; role_bucket: string | null; min_minutes: number;
};
export type ComparisonDeltaMetric = {
  key: string; label: string; unit: string; value_a: number | null; value_b: number | null;
  delta: number | null; pct_diff: number | null; cohort_avg: number | null;
};
export type ComparisonResponse = {
  entity_a: ComparisonEntity;
  entity_b: ComparisonEntity;
  cohort_label: string; cohort_size: number;
  benchmark: { cohort_label: string; cohort_size: number; means: Record<string, number | null>; medians: Record<string, number | null> };
  deltas: ComparisonDeltaMetric[]; shots_a: DatasetSpec; shots_b: DatasetSpec;
  cohort_scatter: DatasetSpec; datasets: DatasetSpec[]; charts: ChartSpec[];
};

export type ComparisonEntity = {
  entity_id: number; entity_name: string; team_name: string; role_bucket: string | null;
  nickname?: string | null;
  matches_played: number; minutes_played: number; eligible: boolean;
  totals: Record<string, number>; per90: Record<string, number | null>; percentiles: Record<string, number | null>;
};

export function fetchComparisonEntities(search = "", signal?: AbortSignal) {
  return apiFetch<ComparisonEntities>("/api/v1/compare/entities?" + new URLSearchParams({ search }), { signal });
}

export function runComparison(request: ComparisonRequest, signal?: AbortSignal) {
  return apiFetch<ComparisonResponse>("/api/v1/compare", {
    method: "POST", body: JSON.stringify(request), signal,
  });
}

export interface ReasoningStep {
  step: string;
  label: string;
  detail: string;
  elapsed_ms?: number | null;
}

export interface TurnResponsePayload {
  turn_id: string;
  client_turn_id?: string | null;
  conversation_id: string;
  turn_index: number;
  user_message: string;
  status: "answered" | "partial" | "clarification" | "unanswerable" | "error";
  answer_markdown: string;
  resolved_entities: Record<string, unknown>;
  effective_filters: Record<string, unknown>;
  generated_sql?: string | null;
  reasoning_steps: ReasoningStep[];
  datasets: DatasetSpec[];
  charts: ChartSpec[];
  usage: {
    model_name?: string | null;
    input_tokens: number;
    cached_tokens: number;
    output_tokens: number;
    reasoning_tokens: number;
    estimated_cost_usd: number;
  };
  replayed: boolean;
  created_at?: string | null;
}

export interface Paginated<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface PlayerSeasonRow {
  player_id: number;
  player_name: string;
  team_id: number;
  team_name: string;
  role_bucket: string | null;
  matches_played: number;
  minutes_played: number;
  goals: number;
  assists: number;
  shots: number;
  shots_on_target: number;
  np_goals: number;
  xg: number;
  npxg: number;
  xa: number;
  key_passes: number;
  goals_minus_xg: number;
  passes_completed: number;
  pass_attempts: number;
  pass_completion_pct: number | null;
  progressive_passes: number;
  pressures: number;
  tackles_interceptions: number;
  yellow_cards: number;
  red_cards: number;
  goals_per90: number | null;
  assists_per90: number | null;
  xg_per90: number | null;
  npxg_per90: number | null;
  xa_per90: number | null;
  progressive_passes_per90: number | null;
  xg_per90_pct_rank: number | null;
  npxg_per90_pct_rank: number | null;
  xa_per90_pct_rank: number | null;
  progressive_passes_per90_pct_rank: number | null;
  tackles_interceptions_per90_pct_rank: number | null;
}

export interface PlayerDetail {
  player: {
    player_id: number;
    player_name: string;
    player_nickname: string | null;
    country_name: string | null;
  };
  season_stats: PlayerSeasonRow[];
  matches: Array<
    Record<string, unknown> & {
      match_id: number;
      match_date: string;
      stage_name: string;
      team_name: string;
      home_team_name: string;
      away_team_name: string;
      home_score: number;
      away_score: number;
      minutes_played: number;
      goals: number;
      assists: number;
      shots: number;
      xg: number;
      key_passes: number;
      progressive_passes: number;
    }
  >;
}

export interface TeamSeasonRow {
  team_id: number;
  team_name: string;
  matches_played: number;
  wins: number;
  draws: number;
  losses: number;
  goals_for: number;
  goals_against: number;
  goal_diff: number;
  shots: number;
  shots_on_target: number;
  xg: number;
  npxg: number;
  goals_minus_xg: number;
  passes_completed: number;
  pass_attempts: number;
  pass_completion_pct: number | null;
  progressive_passes: number;
  avg_possession_share: number | null;
  pressures: number;
  tackles_interceptions: number;
  yellow_cards: number;
  red_cards: number;
}

export interface TeamDetail {
  team: TeamSeasonRow & { country_name: string | null };
  matches: Array<{
    match_id: number;
    match_date: string;
    stage_name: string;
    side: "home" | "away";
    opponent_team_id: number;
    opponent_team_name: string;
    goals_for: number;
    goals_against: number;
    xg: number;
    shots: number;
    possession_events_share: number | null;
    pass_completion_pct: number | null;
  }>;
  squad: PlayerSeasonRow[];
}

export interface MatchListRow {
  match_id: number;
  stage_name: string;
  match_week: number;
  match_date: string;
  kick_off: string | null;
  home_team_id: number;
  home_team_name: string;
  away_team_id: number;
  away_team_name: string;
  home_score: number;
  away_score: number;
  stadium_name: string | null;
  referee_name: string | null;
  home_xg: number | null;
  away_xg: number | null;
}

export interface MatchDetail {
  match: MatchListRow & { stadium_country: string | null };
  team_stats: Array<{
    team_id: number;
    team_name: string;
    side: "home" | "away";
    goals_for: number;
    shots: number;
    shots_on_target: number;
    xg: number;
    npxg: number;
    passes_completed: number;
    pass_attempts: number;
    pass_completion_pct: number | null;
    progressive_passes: number;
    possession_events_share: number | null;
    pressures: number;
    tackles_interceptions: number;
    yellow_cards: number;
    red_cards: number;
  }>;
  lineups: Array<{
    team_id: number;
    team_name: string;
    player_id: number;
    player_name: string;
    jersey_number: number;
    role_bucket: string | null;
    minutes_played: number;
    goals: number;
    assists: number;
    shots: number;
    xg: number;
    key_passes: number;
    progressive_passes: number;
  }>;
  shots: Array<{
    event_id: string;
    team_id: number;
    team_name: string;
    player_id: number;
    player_name: string;
    period: number;
    minute: number;
    second: number;
    statsbomb_xg: number;
    outcome_name: string;
    shot_type_name: string;
    body_part_name: string | null;
    is_goal: boolean;
  }>;
}

export interface MatchEventRow {
  event_id: string;
  event_index: number;
  period: number;
  minute: number;
  second: number;
  type_name: string;
  team_id: number;
  team_name: string;
  player_id: number | null;
  player_name: string | null;
  position_name: string | null;
}

export interface DashboardWidget {
  widget_id: string;
  dashboard_id: string;
  position: number;
  col_span: 1 | 2;
  x: number;
  y: number;
  w: number;
  h: number;
  chart: ChartSpec;
  dataset: DatasetSpec;
  secondary_dataset?: DatasetSpec | null;
  created_at: string;
}

export interface DashboardSummary {
  dashboard_id: string;
  title: string;
  is_current: boolean;
  widget_count: number;
  created_at: string;
  updated_at: string;
}

export interface DashboardDetail {
  dashboard_id: string;
  title: string;
  is_current: boolean;
  created_at: string;
  updated_at: string;
  widgets: DashboardWidget[];
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // Ignore JSON parse failure on non-JSON error responses.
    }
    throw new Error(detail);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export type ConversationSummary = {
  conversation_id: string;
  title: string;
  competition_id: number;
  season_id: number;
  turn_count: number;
  created_at: string;
  updated_at: string;
};

export type ConversationTurn = {
  turn_id: string;
  client_turn_id?: string | null;
  conversation_id: string;
  turn_index: number;
  user_message: string;
  status: string;
  answer_markdown: string;
  reasoning_steps: ReasoningStep[];
  datasets: DatasetSpec[];
  charts: ChartSpec[];
  created_at?: string | null;
};

export type ConversationDetail = {
  conversation_id: string;
  competition_id: number;
  season_id: number;
  created_at: string;
  updated_at: string;
  turns: ConversationTurn[];
};

export async function listConversations(): Promise<ConversationSummary[]> {
  return apiFetch<ConversationSummary[]>("/api/v1/conversations");
}

export async function getConversation(conversationId: string): Promise<ConversationDetail> {
  return apiFetch<ConversationDetail>(`/api/v1/conversations/${conversationId}`);
}

export async function deleteConversation(conversationId: string): Promise<void> {
  await apiFetch<void>(`/api/v1/conversations/${conversationId}`, {
    method: "DELETE",
  });
}

export async function createConversation(): Promise<{ conversation_id: string }> {
  return apiFetch<{ conversation_id: string }>("/api/v1/conversations", {
    method: "POST",
    body: JSON.stringify({ competition_id: 43, season_id: 106 }),
  });
}

export function subscribeToChatRecommendations(
  conversationId: string | null,
  onPrompt: (prompt: string | null) => void,
): () => void {
  const params = new URLSearchParams();
  if (conversationId) params.set("conversation_id", conversationId);
  const query = params.size ? `?${params}` : "";
  const source = new EventSource(`/api/v1/chat/recommendations${query}`);

  source.addEventListener("recommendation", (event: MessageEvent<string>) => {
    if (source.readyState === EventSource.CLOSED) return;
    const { prompt } = JSON.parse(event.data) as { prompt: string };
    onPrompt(prompt);
  });
  source.onerror = () => onPrompt(null);

  return () => {
    source.onerror = null;
    source.close();
  };
}

let dashboardsCache: DashboardSummary[] | null = null;
let dashboardsInflight: Promise<DashboardSummary[]> | null = null;
const dashboardCacheListeners = new Set<(dashboards: DashboardSummary[]) => void>();

function setDashboardsCache(next: DashboardSummary[]) {
  dashboardsCache = next;
  for (const listener of dashboardCacheListeners) {
    listener(next);
  }
}

export function getCachedDashboards(): DashboardSummary[] | null {
  return dashboardsCache;
}

export function subscribeDashboardsCache(
  listener: (dashboards: DashboardSummary[]) => void,
): () => void {
  dashboardCacheListeners.add(listener);
  return () => {
    dashboardCacheListeners.delete(listener);
  };
}

export async function listDashboards(options?: { force?: boolean }): Promise<DashboardSummary[]> {
  if (!options?.force && dashboardsInflight) {
    return dashboardsInflight;
  }
  const request = apiFetch<DashboardSummary[]>("/api/v1/dashboards")
    .then((data) => {
      setDashboardsCache(data);
      return data;
    })
    .finally(() => {
      if (dashboardsInflight === request) {
        dashboardsInflight = null;
      }
    });
  dashboardsInflight = request;
  return request;
}

export async function createDashboard(title = "Untitled Dashboard"): Promise<DashboardDetail> {
  const created = await apiFetch<DashboardDetail>("/api/v1/dashboards", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
  if (dashboardsCache !== null) {
    const summary: DashboardSummary = {
      dashboard_id: created.dashboard_id,
      title: created.title,
      is_current: created.is_current,
      widget_count: created.widgets?.length ?? 0,
      created_at: created.created_at,
      updated_at: created.updated_at,
    };
    setDashboardsCache([
      summary,
      ...dashboardsCache.map((d) => ({ ...d, is_current: false })),
    ]);
  }
  return created;
}

export async function getCurrentDashboard(): Promise<DashboardDetail> {
  return apiFetch<DashboardDetail>("/api/v1/dashboards/current");
}

export async function getDashboard(dashboardId: string): Promise<DashboardDetail> {
  return apiFetch<DashboardDetail>(`/api/v1/dashboards/${dashboardId}`);
}

export async function updateDashboardTitle(
  dashboardId: string,
  title: string,
): Promise<DashboardSummary> {
  const updated = await apiFetch<DashboardSummary>(`/api/v1/dashboards/${dashboardId}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
  if (dashboardsCache !== null) {
    setDashboardsCache(
      dashboardsCache.map((d) => (d.dashboard_id === dashboardId ? updated : d)),
    );
  }
  return updated;
}

export async function deleteDashboard(dashboardId: string): Promise<void> {
  await apiFetch<void>(`/api/v1/dashboards/${dashboardId}`, {
    method: "DELETE",
  });
  if (dashboardsCache !== null) {
    setDashboardsCache(dashboardsCache.filter((d) => d.dashboard_id !== dashboardId));
  }
}

export async function addDashboardWidget(
  dashboardId: string,
  payload: {
    chart: ChartSpec;
    dataset: DatasetSpec;
    secondary_dataset?: DatasetSpec | null;
    col_span?: 1 | 2;
  },
): Promise<DashboardWidget> {
  return apiFetch<DashboardWidget>(`/api/v1/dashboards/${dashboardId}/widgets`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateDashboardLayout(
  dashboardId: string,
  items: { widget_id: string; x: number; y: number; w: number; h: number }[],
): Promise<DashboardDetail> {
  return apiFetch<DashboardDetail>(`/api/v1/dashboards/${dashboardId}/layout`, {
    method: "PUT",
    body: JSON.stringify({ items }),
  });
}

export async function updateDashboardWidget(
  dashboardId: string,
  widgetId: string,
  patch: { title?: string; subtitle?: string; position?: number; col_span?: 1 | 2 },
): Promise<DashboardDetail> {
  return apiFetch<DashboardDetail>(`/api/v1/dashboards/${dashboardId}/widgets/${widgetId}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export async function deleteDashboardWidget(
  dashboardId: string,
  widgetId: string,
): Promise<DashboardDetail> {
  return apiFetch<DashboardDetail>(`/api/v1/dashboards/${dashboardId}/widgets/${widgetId}`, {
    method: "DELETE",
  });
}

export interface SSEProgressEvent {
  node: string;
  stage?: string;
  phase?: "start" | "done";
  label: string;
  detail: string;
  elapsed_ms: number;
  generated_sql?: string | null;
  status?: string | null;
}

export interface SSEToolEvent {
  toolCallId: string;
  toolName: string;
  args: Record<string, JsonScalar>;
  result?: Record<string, JsonScalar>;
  isError?: boolean;
}

export interface SSEVisualsEvent {
  datasets: DatasetSpec[];
  charts: ChartSpec[];
}

export type TurnStreamEvent =
  | { event: "turn_started"; data: { turn_id: string } }
  | { event: "progress"; data: SSEProgressEvent }
  | { event: "tool_start"; data: SSEToolEvent }
  | { event: "tool_result"; data: SSEToolEvent }
  | { event: "visuals"; data: SSEVisualsEvent }
  | { event: "answer_start"; data: Record<string, never> }
  | { event: "text_delta"; data: { delta: string } }
  | { event: "response"; data: TurnResponsePayload };

export async function* streamConversationTurn(
  conversationId: string,
  clientTurnId: string,
  message: string,
  signal?: AbortSignal,
): AsyncGenerator<TurnStreamEvent> {
  const res = await fetch(`/api/v1/conversations/${conversationId}/turns`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ client_turn_id: clientTurnId, message }),
    signal,
  });

  if (!res.ok || !res.body) {
    let detail = `Request failed (${res.status})`;
    try {
      const errBody = (await res.json()) as { detail?: string };
      if (errBody.detail) detail = errBody.detail;
    } catch {
      // Ignore parse failure.
    }
    throw new Error(detail);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let receivedResponse = false;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() ?? "";

      for (const block of blocks) {
        if (!block.trim()) continue;
        let eventName = "message";
        const dataLines: string[] = [];
        for (const line of block.split("\n")) {
          if (line.startsWith("event:")) {
            eventName = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            dataLines.push(line.slice(5).trim());
          }
        }
        if (!dataLines.length) continue;
        const parsed = JSON.parse(dataLines.join("\n"));
        if (eventName === "turn_started") {
          yield { event: "turn_started", data: parsed as { turn_id: string } };
        } else if (eventName === "progress") {
          yield { event: "progress", data: parsed as SSEProgressEvent };
        } else if (eventName === "tool_start") {
          yield { event: "tool_start", data: parsed as SSEToolEvent };
        } else if (eventName === "tool_result") {
          yield { event: "tool_result", data: parsed as SSEToolEvent };
        } else if (eventName === "visuals") {
          yield { event: "visuals", data: parsed as SSEVisualsEvent };
        } else if (eventName === "answer_start") {
          yield { event: "answer_start", data: {} };
        } else if (eventName === "text_delta") {
          yield { event: "text_delta", data: parsed as { delta: string } };
        } else if (eventName === "response") {
          receivedResponse = true;
          yield { event: "response", data: parsed as TurnResponsePayload };
        } else if (eventName === "error") {
          throw new Error(parsed.message ?? "Turn execution failed");
        }
      }
    }
  } finally {
    reader.releaseLock();
  }

  if (!receivedResponse) {
    throw new Error("Stream ended before a response event arrived.");
  }
}

export type XPassHeight = "Ground Pass" | "Low Pass" | "High Pass";

export type XPassDifficultyBand = "Easy" | "Medium" | "Hard" | "Very Hard";

export type XPassPredictRequest = {
  start_x: number;
  start_y: number;
  end_x: number;
  end_y: number;
  under_pressure: boolean;
  height_name: XPassHeight;
  is_cross: boolean;
  model_alias?: string;
};

export type XPassContribution = {
  feature: string;
  label: string;
  value: number;
  delta: number;
};

type XPassModelIdentity = {
  model_name: string;
  model_version: string;
  model_alias: string;
  mlflow_run_id: string;
  feature_schema_version: string;
  dataset_revision: string;
};

type XPassCorpus = {
  dataset_key: string;
  display_label: string;
  train_match_count: number;
  train_pass_count: number;
};

export type XPassModelInfo = XPassModelIdentity & XPassCorpus & {
  refit_all_matches: boolean;
  model_family?: string | null;
  feature_count?: number | null;
  cv_metrics?: Record<string, number>;
};

export type XPassModelsResponse = {
  default_alias: string;
  models: XPassModelInfo[];
};

export type XPassPredictResponse = XPassModelIdentity & Partial<{
  [Key in keyof XPassCorpus]: XPassCorpus[Key] | null;
}> & {
  probability: number;
  difficulty_band: XPassDifficultyBand;
  derived_features: Record<string, number>;
  contributions: XPassContribution[];
  elapsed_ms: number;
};

export function fetchXPassModels(signal?: AbortSignal): Promise<XPassModelsResponse> {
  return apiFetch<XPassModelsResponse>("/api/v1/xpass/models", { signal, cache: "no-store" });
}

export function predictXPass(
  payload: XPassPredictRequest,
  signal?: AbortSignal,
): Promise<XPassPredictResponse> {
  return apiFetch<XPassPredictResponse>("/api/v1/xpass/predict", {
    method: "POST",
    body: JSON.stringify(payload),
    signal,
  });
}
